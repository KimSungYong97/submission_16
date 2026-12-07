from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from service.valuation.valuation import ValuationRecord


def warn_missing_limit_rule(
    warnings: list[str],
    fund_code: str,
    limit_code: str,
    target_code: str = "",
) -> None:
    """펀드별 한도기준(07_한도기준.csv)이 누락된 경우 경고를 남깁니다."""
    target_part = f" / 대상({target_code})" if target_code else ""
    warnings.append(
        f"[누락/한도] {fund_code} [{limit_code}{target_part}]: "
        f"07_한도기준.csv에 해당 한도기준 없음 -> 판정 보류/미적용"
    )


def warn_invalid_limit_rate(
    warnings: list[str],
    fund_code: str,
    limit_code: str,
    target_code: str,
    raw_rate: object,
) -> None:
    """한도비율이 누락되었거나 숫자로 변환할 수 없을 때 경고를 남깁니다."""
    warnings.append(
        f"[누락/정합성] {fund_code} [{limit_code} / {target_code}]: "
        f"한도비율({raw_rate}) 누락 또는 형식 오류 -> 판정 불가"
    )


def warn_non_positive_nav(
    warnings: list[str],
    fund_code: str,
    nav_krw: Decimal,
) -> None:
    """펀드 NAV가 0 이하일 때 NAV 대비 비율 산출에 유의하도록 경고를 남깁니다."""
    warnings.append(
        f"[기준일/유의] {fund_code}: NAV가 {nav_krw}원(0 이하)이어서 "
        f"한도 대비 비율 산출 불가(0.00% 처리)"
    )


def warn_missing_borrower_group(
    warnings: list[str],
    fund_code: str,
    asset_code: str,
    asset_name: str,
) -> None:
    """L02 동일차주그룹 집계 시 차주그룹 정보가 비어 있는 자산을 경고합니다."""
    warnings.append(
        f"[누락/정합성] {fund_code} / {asset_code} ({asset_name}): "
        f"L02 점검용 차주그룹 값 누락 -> '미분류' 그룹으로 집계"
    )


def warn_limit_breached(
    warnings: list[str],
    fund_code: str,
    limit_code: str,
    limit_name: str,
    target_code: str,
    exposure_krw: Decimal,
    nav_krw: Decimal,
    ratio_pct: Decimal,
    limit_pct: Decimal,
) -> None:
    """한도비율을 초과한 항목을 판단 기록용 경고로 남깁니다."""
    target_desc = f" ({target_code})" if target_code else ""
    warnings.append(
        f"[한도초과] {fund_code} [{limit_code} {limit_name}{target_desc}]: "
        f"비율 {ratio_pct:.2f}% > 한도 {limit_pct:.2f}% "
        f"(익스포저={exposure_krw}원, NAV={nav_krw}원)"
    )


def _has_special_flag(item: object) -> bool:
    """오래된 평가(is_stale) 또는 대체 환율(is_fallback_fx) 플래그 여부를 확인합니다."""
    return bool(
        getattr(item, "is_stale", False) or getattr(item, "is_fallback_fx", False)
    )


def warn_special_valuation_in_exposure(
    warnings: list[str],
    fund_code: str,
    limit_code: str,
    target_code: str,
    notes: list[str] | None = None,
    flagged_records: list[ValuationRecord] | None = None,
) -> None:
    """
    오래된 평가(is_stale)나 대체 환율(is_fallback_fx) 플래그가 있는 자산의 귀속액이
    한도 점검 익스포저에 포함된 경우에만 판단 근거를 남깁니다.
    """
    reasons: list[str] = []

    if flagged_records:
        for rec in flagged_records:
            if _has_special_flag(rec):
                label = (getattr(rec, "note", "") or "").strip() or (
                    f"{getattr(rec, 'asset_code', '')} 특이 평가 반영"
                ).strip()
                if label and label not in reasons:
                    reasons.append(label)

    # limit_check.py에서 이미 is_stale/is_fallback_fx가 True인 자산의 사유만 넘긴 경우
    if not reasons and notes:
        for n in notes:
            cleaned = str(n).strip()
            if cleaned and cleaned not in reasons:
                reasons.append(cleaned)

    if reasons:
        target_desc = f" ({target_code})" if target_code else ""
        warnings.append(
            f"[평가유의/한도] {fund_code} [{limit_code}{target_desc}]: "
            f"특이 평가 반영 자산 포함 -> {' | '.join(reasons)}"
        )