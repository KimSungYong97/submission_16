from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_DOWN

import pandas as pd

from file_io.data_loader import latest_by_date, parse_decimal


def to_decimal_or_none(val: object) -> Decimal | None:
    """문자열/숫자/Decimal 값을 Decimal로 변환합니다(% 기호 포함 시 제거)."""
    if isinstance(val, Decimal):
        return val
    if val is None or pd.isna(val):
        return None
    cleaned = str(val).strip().replace("%", "")
    return parse_decimal(cleaned)


def get_latest_balance(
    df: pd.DataFrame,
    fund_code: str,
    fund_name: str,
    as_of_date: date,
    amount_col: str,
    label: str,
    warnings: list[str],
) -> Decimal:
    """
    특정 펀드의 기준일(당일 포함) 이하 가장 최근 현금 또는 부채 금액을 반환합니다.
    기준일 이하 값이 없으면 0원으로 처리하고 판단 기록용 경고를 남깁니다.
    """
    if df.empty or "펀드코드" not in df.columns or "기준일" not in df.columns:
        warnings.append(
            f"[누락/대체] {fund_code} ({fund_name}): {label} 데이터 부재 -> 0원 적용"
        )
        return Decimal("0")

    fund_df = df[(df["펀드코드"] == fund_code) & df["기준일"].notna()].copy()
    if fund_df.empty:
        warnings.append(
            f"[누락/대체] {fund_code} ({fund_name}): {label} 이력 없음 -> 0원 적용"
        )
        return Decimal("0")

    eligible_df = fund_df[fund_df["기준일"] <= as_of_date].copy()
    if eligible_df.empty:
        max_future = fund_df["기준일"].max()
        warnings.append(
            f"[기준일/누락] {fund_code} ({fund_name}): 기준일({as_of_date}) 이하 {label} 없음 "
            f"(기준일 이후 이력만 존재: {max_future}) -> 0원 적용"
        )
        return Decimal("0")

    latest = latest_by_date(
        eligible_df,
        group_cols="펀드코드",
        date_col="기준일",
        as_of_date=as_of_date,
    )
    if latest.empty:
        warnings.append(
            f"[누락/대체] {fund_code} ({fund_name}): 기준일({as_of_date}) {label} 최신 행 선택 실패 -> 0원 적용"
        )
        return Decimal("0")

    chosen_date = latest.iloc[0].get("기준일")
    val = to_decimal_or_none(latest.iloc[0].get(amount_col))
    if val is None:
        warnings.append(
            f"[누락/대체] {fund_code} ({fund_name}): 기준일({as_of_date}) {label} 금액 누락 -> 0원 적용"
        )
        return Decimal("0")

    if isinstance(chosen_date, date) and chosen_date < as_of_date:
        warnings.append(
            f"[기준일/대체] {fund_code} ({fund_name}): 기준일({as_of_date}) 당일 {label} 없어 "
            f"직전 일자({chosen_date}) 잔액({val:,}원) 적용"
        )

    return val.quantize(Decimal("1"), rounding=ROUND_DOWN)