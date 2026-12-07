from __future__ import annotations

from datetime import date
from decimal import Decimal


def warn_zero_or_negative_prev_nav(
    warnings: list[str],
    fund_code: str,
    prev_as_of_date: date,
    prev_nav_krw: Decimal,
) -> None:
    """전분기 NAV가 0이라 증감률을 계산할 수 없을 때 경고를 남깁니다."""
    warnings.append(
        f"[S-01 산출불가] {fund_code}: 전분기({prev_as_of_date}) NAV가 "
        f"{prev_nav_krw}원(0) -> 증감률 공란 처리"
    )


def warn_negative_prev_nav(
    warnings: list[str],
    fund_code: str,
    prev_as_of_date: date,
    prev_nav_krw: Decimal,
) -> None:
    """전분기 NAV가 음수일 때 절댓값 분모로 증감률을 산출했음을 경고로 남깁니다."""
    warnings.append(
        f"[S-01 음수기준] {fund_code}: 전분기({prev_as_of_date}) NAV가 "
        f"{prev_nav_krw}원(음수) -> |전분기 NAV| 분모로 증감률 산출"
    )


def warn_missing_period_fund(
    warnings: list[str],
    fund_code: str,
    prev_as_of_date: date,
    curr_as_of_date: date,
    has_prev: bool,
    has_curr: bool,
) -> None:
    """두 기준일 중 한 시점에만 펀드가 존재하는 경우 경고를 남깁니다."""
    if has_prev and not has_curr:
        warnings.append(
            f"[S-01 기준일차이] {fund_code}: {prev_as_of_date}에만 존재하고 "
            f"{curr_as_of_date} 결과에는 없음(당분기 0원 간주)"
        )
    elif has_curr and not has_prev:
        warnings.append(
            f"[S-01 기준일차이] {fund_code}: {curr_as_of_date}에만 존재하고 "
            f"{prev_as_of_date} 결과에는 없음(전분기 0원 간주)"
        )


def warn_no_asset_contribution_change(
    warnings: list[str],
    fund_code: str,
    prev_as_of_date: date,
    curr_as_of_date: date,
) -> None:
    """기초자산 펀드귀속액 변화가 전혀 없는 경우 경고를 남깁니다."""
    warnings.append(
        f"[S-01 기여없음] {fund_code}: {prev_as_of_date}->{curr_as_of_date} "
        f"기초자산 귀속액 변동 없음"
    )