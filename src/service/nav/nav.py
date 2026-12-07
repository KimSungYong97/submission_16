from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, ROUND_DOWN
from pathlib import Path
from typing import Any

import pandas as pd

from file_io.data_loader import load_assets, load_cash_debts, load_funds, load_holdings
from service.nav.nav_audit import (
    warn_empty_holdings,
    warn_future_acquisition,
    warn_future_fund_inception,
    warn_invalid_share,
    warn_maturity_mismatch,
    warn_missing_valuation_asset,
    warn_redeemed_in_holdings,
    warn_share_sum_mismatch,
    warn_special_valuation_applied,
    warn_unvalued_asset,
)
from service.nav.nav_balance import get_latest_balance, to_decimal_or_none
from service.valuation.valuation_selector import ValuationRecord


@dataclass
class FundAssetAttribution:
    """기초자산·펀드 조합별 펀드귀속액 및 판단 근거 추적용 데이터"""
    fund_code: str
    fund_name: str
    asset_code: str
    asset_name: str
    eval_date: date | None
    krw_amount_dec: Decimal
    share_pct_dec: Decimal
    attributed_krw_dec: Decimal
    valuation_note: str = ""
    is_stale: bool = False
    is_fallback_fx: bool = False


@dataclass
class FundNavResult:
    """펀드별 NAV 산출 결과 및 해당 펀드에 반영된 기초자산 내역"""
    fund_code: str
    fund_name: str
    as_of_date: date
    asset_sum_krw_dec: Decimal
    cash_krw_dec: Decimal
    debt_krw_dec: Decimal
    nav_krw_dec: Decimal
    attributions: list[FundAssetAttribution] = field(default_factory=list)


def _to_date_or_none(val: Any) -> date | None:
    """날짜/문자열/Timestamp 값을 date 객체로 변환합니다."""
    if isinstance(val, date) and not isinstance(val, datetime):
        return val
    if isinstance(val, datetime):
        return val.date()
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    s = str(val).strip()
    if not s or s.lower() in {"nan", "nat", "none", "-"}:
        return None
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        parsed = pd.to_datetime(s, errors="coerce")
        if pd.isna(parsed):
            return None
        return parsed.date()


def calc_attributed_krw(krw_amount_dec: Decimal, share_pct_dec: Decimal) -> Decimal:
    """
    단일 (기초자산, 펀드) 조합의 펀드귀속액을 계산합니다.
    공식: 원화평가액 × 지분율 ÷ 100 (원 미만 절사, ROUND_DOWN)
    """
    raw = (krw_amount_dec * share_pct_dec) / Decimal("100")
    return raw.quantize(Decimal("1"), rounding=ROUND_DOWN)


def calculate_fund_attributions(
    holdings_df,
    valuation_records: list[ValuationRecord],
    as_of_date: date = date(2026, 9, 30),
    maturity_by_code: dict[str, date | None] | None = None,
    eligible_fund_codes: set[str] | None = None,
    warnings: list[str] | None = None,
) -> tuple[list[FundAssetAttribution], list[str]]:
    """
    보유 지분율 데이터를 순회하며 유효한 기초자산·펀드 조합별 펀드귀속액을 계산합니다.
- 기준일 이후 취득 자산, 지분율 오류/누락, 미존재 자산, 상환완료 자산, 원화평가액 미산출 자산은 제외하고 경고합니다.
- 만기일과 상태/평가기준일 불일치, 지분율 합계 100% 불일치, 특이 평가 반영도 경고합니다.
    """
    out_warnings = warnings if warnings is not None else []
    maturity_map = maturity_by_code or {}
    records_by_code = {rec.asset_code: rec for rec in valuation_records}

    attributions: list[FundAssetAttribution] = []
    share_sum_by_asset: dict[str, Decimal] = {}
    reported_redeemed: set[tuple[str, str]] = set()
    reported_unvalued: set[tuple[str, str]] = set()
    checked_maturity: set[tuple[str, str]] = set()
    seen_holdings_pairs: set[tuple[str, str]] = set()

    if holdings_df.empty:
        warn_empty_holdings(out_warnings)
        return attributions, out_warnings

    for _, row in holdings_df.iterrows():
        fund_code = str(row.get("펀드코드", "")).strip().upper()
        fund_name = str(row.get("펀드명", "")).strip()
        asset_code = str(row.get("자산코드", "")).strip().upper()

        if eligible_fund_codes is not None and fund_code not in eligible_fund_codes:
            continue

        acq_date = _to_date_or_none(row.get("취득일"))
        if acq_date is not None and acq_date > as_of_date:
            warn_future_acquisition(out_warnings, fund_code, asset_code, acq_date, as_of_date)
            continue

        share_pct_dec = to_decimal_or_none(row.get("지분율_dec", row.get("지분율")))
        if share_pct_dec is None or share_pct_dec < Decimal("0"):
            warn_invalid_share(out_warnings, fund_code, asset_code, share_pct_dec)
            continue

        rec = records_by_code.get(asset_code)
        if rec is None:
            warn_missing_valuation_asset(out_warnings, fund_code, asset_code)
            continue

        pair = (fund_code, asset_code)
        if pair in seen_holdings_pairs:
            continue
        seen_holdings_pairs.add(pair)

        # 만기일 vs 상태/평가기준일 불일치 점검(조합당 1회 기록)
        if pair not in checked_maturity:
            checked_maturity.add(pair)
            warn_maturity_mismatch(
                warnings=out_warnings,
                fund_code=fund_code,
                asset_code=asset_code,
                asset_name=rec.asset_name,
                status=rec.status,
                maturity_date=maturity_map.get(asset_code),
                eval_date=rec.eval_date,
                as_of_date=as_of_date,
            )

        if rec.status == "상환완료":
            if pair not in reported_redeemed:
                reported_redeemed.add(pair)
                warn_redeemed_in_holdings(out_warnings, fund_code, rec, share_pct_dec)
            continue

        if not rec.included_in_nav or rec.krw_amount_dec is None:
            if pair not in reported_unvalued:
                reported_unvalued.add(pair)
                warn_unvalued_asset(out_warnings, fund_code, rec)
            continue

        share_sum_by_asset[asset_code] = (
            share_sum_by_asset.get(asset_code, Decimal("0")) + share_pct_dec
        )
        warn_special_valuation_applied(out_warnings, fund_code, rec)

        attributed_krw = calc_attributed_krw(rec.krw_amount_dec, share_pct_dec)
        attributions.append(
            FundAssetAttribution(
                fund_code=fund_code,
                fund_name=fund_name,
                asset_code=asset_code,
                asset_name=rec.asset_name,
                eval_date=rec.eval_date,
                krw_amount_dec=rec.krw_amount_dec,
                share_pct_dec=share_pct_dec,
                attributed_krw_dec=attributed_krw,
                valuation_note=rec.note,
                is_stale=bool(getattr(rec, "is_stale", False)),
                is_fallback_fx=bool(getattr(rec, "is_fallback_fx", False)),
            )
        )

    warn_share_sum_mismatch(out_warnings, share_sum_by_asset, records_by_code)
    return attributions, out_warnings


def calculate_fund_navs(
    valuation_records: list[ValuationRecord],
    data_dir: Path = Path("data"),
    as_of_date: date = date(2026, 9, 30),
    funds_filename: str = "01_펀드.csv",
    assets_filename: str = "02_기초자산.csv",
    holdings_filename: str = "03_보유내역.csv",
    cash_debt_filename: str = "06_펀드현금부채.csv",
) -> tuple[list[FundNavResult], list[str]]:
    """
    F-02 메인 실행 함수: 펀드별 기초자산귀속액 합계 + 기준일 현금 - 기준일 부채로 NAV를 산출합니다.
    펀드 마스터, 기초자산 만기일, 보유내역, 현금·부채 CSV를 불러와 계산하고 결과와 경고를 반환합니다.
    """
    base_dir = Path(data_dir)
    warnings: list[str] = []

    funds_df = load_funds(base_dir / funds_filename)
    assets_df = load_assets(base_dir / assets_filename)
    holdings_df = load_holdings(base_dir / holdings_filename)
    cash_debt_df = load_cash_debts(base_dir / cash_debt_filename)

    maturity_by_code: dict[str, date | None] = {}
    if not assets_df.empty and "자산코드" in assets_df.columns and "만기일" in assets_df.columns:
        for _, a_row in assets_df.iterrows():
            code = str(a_row.get("자산코드", "")).strip().upper()
            maturity_by_code[code] = _to_date_or_none(a_row.get("만기일"))

    active_funds: list[tuple[str, str]] = []
    eligible_fund_codes: set[str] = set()
    if not funds_df.empty:
        for _, f_row in funds_df.iterrows():
            fund_code = str(f_row.get("펀드코드", "")).strip().upper()
            fund_name = str(f_row.get("펀드명", "")).strip()
            inception_date = _to_date_or_none(f_row.get("설정일"))
            if inception_date is not None and inception_date > as_of_date:
                warn_future_fund_inception(
                    warnings, fund_code, fund_name, inception_date, as_of_date
                )
                continue
            active_funds.append((fund_code, fund_name))
            eligible_fund_codes.add(fund_code)

    attributions, warnings = calculate_fund_attributions(
        holdings_df=holdings_df,
        valuation_records=valuation_records,
        as_of_date=as_of_date,
        maturity_by_code=maturity_by_code,
        eligible_fund_codes=eligible_fund_codes,
        warnings=warnings,
    )

    attrs_by_fund: dict[str, list[FundAssetAttribution]] = {}
    for attr in attributions:
        attrs_by_fund.setdefault(attr.fund_code, []).append(attr)

    results: list[FundNavResult] = []
    for fund_code, fund_name in active_funds:
        fund_attrs = sorted(
            attrs_by_fund.get(fund_code, []),
            key=lambda item: item.asset_code,
        )
        for item in fund_attrs:
            if not item.fund_name:
                item.fund_name = fund_name

        asset_sum = sum(
            (item.attributed_krw_dec for item in fund_attrs),
            Decimal("0"),
        )
        cash_krw = get_latest_balance(
            cash_debt_df, fund_code, fund_name, as_of_date, "현금_dec", "현금", warnings
        )
        debt_krw = get_latest_balance(
            cash_debt_df, fund_code, fund_name, as_of_date, "부채_dec", "부채", warnings
        )
        nav_krw = asset_sum + cash_krw - debt_krw

        results.append(
            FundNavResult(
                fund_code=fund_code,
                fund_name=fund_name,
                as_of_date=as_of_date,
                asset_sum_krw_dec=asset_sum,
                cash_krw_dec=cash_krw,
                debt_krw_dec=debt_krw,
                nav_krw_dec=nav_krw,
                attributions=fund_attrs,
            )
        )

    results.sort(key=lambda r: r.fund_code)
    return results, warnings


def get_fund_asset_breakdown(
    nav_results: list[FundNavResult],
    fund_code: str,
) -> list[FundAssetAttribution]:
    """산출된 NAV 결과에서 특정 펀드코드에 반영된 기초자산 귀속 내역 목록을 조회합니다."""
    target = fund_code.strip().upper()
    for res in nav_results:
        if res.fund_code == target:
            return res.attributions
    return []