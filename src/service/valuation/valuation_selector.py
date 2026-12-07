from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import pandas as pd

from file_io.data_loader import latest_by_date

DEFAULT_STALE_EVAL_DAYS = 30 * 3


@dataclass
class ValuationRecord:
    """기초자산별 F-01 평가 및 원화 환산 결과"""
    asset_code: str
    asset_name: str
    asset_type: str
    currency: str
    status: str
    included_in_nav: bool
    note: str
    eval_date: date | None = None
    eval_amount_dec: Decimal | None = None
    fx_rate_dec: Decimal | None = None
    krw_amount_dec: Decimal | None = None
    is_stale: bool = False
    is_fallback_fx: bool = False


def build_excluded_record(
    asset_row: pd.Series,
    note: str,
    eval_date: date | None = None,
    eval_amount_dec: Decimal | None = None,
    is_stale: bool = False,
    is_fallback_fx: bool = False,
) -> ValuationRecord:
    """평가·환산에서 제외되거나 원화 환산이 보류된 자산을 동일한 ValuationRecord 형태로 기록"""
    return ValuationRecord(
        asset_code=str(asset_row.get("자산코드", "")).strip().upper(),
        asset_name=str(asset_row.get("자산명", "")).strip(),
        asset_type=str(asset_row.get("자산유형", "")).strip(),
        currency=str(asset_row.get("통화", "")).strip().upper(),
        status=str(asset_row.get("상태", "")).strip(),
        included_in_nav=False,
        note=note,
        eval_date=eval_date,
        eval_amount_dec=eval_amount_dec,
        fx_rate_dec=None,
        krw_amount_dec=None,
        is_stale=is_stale,
        is_fallback_fx=is_fallback_fx,
    )


def handle_redeemed_asset(asset_row: pd.Series) -> ValuationRecord:
    """상환완료 기초자산을 결과에 기록하고 이후 평가/환산 과정을 진행하지 않음"""
    return build_excluded_record(
        asset_row=asset_row,
        note="상환완료 자산으로 후속 평가·환산 제외",
    )


def select_applicable_valuation(
    val_df: pd.DataFrame,
    asset_code: str,
    as_of_date: date,
    stale_days: int = DEFAULT_STALE_EVAL_DAYS,
) -> tuple[pd.Series | None, str, str | None]:
    """
    평가기준일이 기준일(당일 포함) 이하인 평가 중 가장 최근 1건을 선택합니다.
    선택된 평가가 stale_days 이상 오래된 경우 경고 메시지도 함께 반환합니다.
    반환값: (선택된 행 또는 None, 사유/메모 문자열, 오래된 평가 경고 또는 None)
    """
    if val_df.empty:
        return None, "평가이력 데이터 비어 있음", None

    target_code = asset_code.strip().upper()
    target_df = val_df[
        (val_df["자산코드"] == target_code) & val_df["평가기준일"].notna()
    ]
    if target_df.empty:
        return None, "해당 자산의 평가이력 없음", None

    eligible_df = target_df[target_df["평가기준일"] <= as_of_date]
    if eligible_df.empty:
        max_future_date = target_df["평가기준일"].max()
        return (
            None,
            f"기준일({as_of_date}) 이후 평가이력만 존재(최신 이력일: {max_future_date})하여 진행 불가",
            None,
        )

    latest_df = latest_by_date(
        eligible_df,
        group_cols="자산코드",
        date_col="평가기준일",
        as_of_date=as_of_date,
    )
    if latest_df.empty:
        return None, "적용 가능한 평가이력 없음", None

    chosen = latest_df.iloc[0]
    chosen_date = chosen["평가기준일"]
    stale_warn: str | None = None

    if isinstance(chosen_date, date):
        elapsed_days = (as_of_date - chosen_date).days
        if elapsed_days >= stale_days:
            stale_warn = (
                f"오래된 평가 적용(평가기준일: {chosen_date}, 기준일 대비 {elapsed_days}일 경과)"
            )

    return chosen, f"적용 평가 선택 완료(평가기준일: {chosen_date})", stale_warn