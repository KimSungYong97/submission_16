from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

from file_io.data_loader import load_assets, load_fx_rates, load_valuations
from service.valuation.valuation_fx import to_krw_amount
from service.valuation.valuation_selector import (
    DEFAULT_STALE_EVAL_DAYS,
    ValuationRecord,
    build_excluded_record,
    handle_redeemed_asset,
    select_applicable_valuation,
)

__all__ = [
    "DEFAULT_STALE_EVAL_DAYS",
    "ValuationRecord",
    "build_excluded_record",
    "handle_redeemed_asset",
    "run_valuation",
    "select_applicable_valuation",
    "to_krw_amount",
]


def run_valuation(
    data_dir: Path = Path("data"),
    as_of_date: date = date(2026, 9, 30),
    stale_days: int = DEFAULT_STALE_EVAL_DAYS,
) -> tuple[list[ValuationRecord], list[str]]:
    """F-01 전체 흐름을 관리하며 자산별 평가 결과와 경고 목록을 반환"""
    base_dir = Path(data_dir)
    assets_df = load_assets(base_dir / "02_기초자산.csv")
    val_df = load_valuations(base_dir / "04_평가이력.csv")
    fx_df = load_fx_rates(base_dir / "05_환율.csv")

    records: list[ValuationRecord] = []
    warnings: list[str] = []

    for _, asset_row in assets_df.iterrows():
        asset_code = str(asset_row.get("자산코드", "")).strip().upper()
        asset_name = str(asset_row.get("자산명", "")).strip()
        asset_type = str(asset_row.get("자산유형", "")).strip()
        currency = str(asset_row.get("통화", "")).strip().upper()
        status = str(asset_row.get("상태", "")).strip()

        # 1. 상환완료 자산 처리
        if status == "상환완료":
            records.append(handle_redeemed_asset(asset_row))
            continue

        # 2. 적용할 평가 1건 선택(기준일 당일 포함 이하 중 최신 1건, 기준일 이후 미사용)
        selected_val, sel_note, stale_warn = select_applicable_valuation(
            val_df, asset_code, as_of_date, stale_days=stale_days
        )
        if selected_val is None:
            msg = f"{asset_code} ({asset_name}): {sel_note}"
            warnings.append(msg)
            records.append(build_excluded_record(asset_row=asset_row, note=sel_note))
            continue

        eval_date = selected_val.get("평가기준일")
        amount_dec = selected_val.get("평가금액_dec")
        is_stale = stale_warn is not None
        if not isinstance(eval_date, date) or not isinstance(amount_dec, Decimal):
            fail_note = "평가일 또는 평가금액(_dec) 파싱 실패"
            warnings.append(f"{asset_code} ({asset_name}): {fail_note}")
            records.append(
                build_excluded_record(
                    asset_row=asset_row,
                    note=fail_note,
                    eval_date=eval_date if isinstance(eval_date, date) else None,
                    is_stale=is_stale,
                )
            )
            continue

        notes = [sel_note]
        if stale_warn is not None:
            warnings.append(f"{asset_code} ({asset_name}): {stale_warn}")
            notes.append(stale_warn)

        # 3. 원화 가치 산출(기준일 환율 -> 가장 가까운 일자 대체 환율 -> 통화 환율 부재 시 빈칸 처리)
        fx_rate_dec, krw_amount_dec, fx_warn = to_krw_amount(
            amount_dec, currency, fx_df, as_of_date
        )
        if fx_rate_dec is None or krw_amount_dec is None:
            missing_note = fx_warn or f"{as_of_date} {currency} 환율 정보 없음"
            warnings.append(f"{asset_code} ({asset_name}): {missing_note}")
            records.append(
                build_excluded_record(
                    asset_row=asset_row,
                    note=" / ".join(notes + [missing_note]),
                    eval_date=eval_date,
                    eval_amount_dec=amount_dec,
                    is_stale=is_stale,
                )
            )
            continue

        is_fallback_fx = fx_warn is not None
        if fx_warn is not None:
            warnings.append(f"{asset_code} ({asset_name}): {fx_warn}")
            notes.append(fx_warn)

        records.append(
            ValuationRecord(
                asset_code=asset_code,
                asset_name=asset_name,
                asset_type=asset_type,
                currency=currency,
                status=status,
                included_in_nav=True,
                note=" / ".join(notes),
                eval_date=eval_date,
                eval_amount_dec=amount_dec,
                fx_rate_dec=fx_rate_dec,
                krw_amount_dec=krw_amount_dec,
                is_stale=is_stale,
                is_fallback_fx=is_fallback_fx,
            )
        )

    records.sort(key=lambda r: r.asset_code)
    return records, warnings