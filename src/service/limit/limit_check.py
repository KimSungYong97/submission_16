from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

from file_io.data_loader import load_assets, load_limits
from service.limit.limit_audit import (
    warn_limit_breached,
    warn_missing_borrower_group,
    warn_missing_limit_rule,
    warn_non_positive_nav,
    warn_special_valuation_in_exposure,
)
from service.limit.limit_rules import (
    LimitRuleSpec,
    build_asset_meta_map,
    build_limit_rules,
    matches_filters,
)
from service.nav.nav import FundAssetAttribution, FundNavResult


@dataclass
class LimitCheckResult:
    """펀드별 투자한도 점검 1건 결과"""

    fund_code: str
    fund_name: str
    limit_code: str
    limit_name: str
    target_code: str
    exposure_krw_dec: Decimal
    nav_krw_dec: Decimal
    ratio_pct_dec: Decimal
    limit_pct_dec: Decimal | None
    status: str  # '초과' | '준수' | '한도미설정'


def calc_limit_ratio_pct(exposure_krw_dec: Decimal, nav_krw_dec: Decimal) -> Decimal:
    """
    비율 = 익스포저 ÷ NAV × 100
    소수점 셋째 자리에서 반올림하여 소수점 둘째 자리(0.01)까지 반환합니다.
    """
    if nav_krw_dec <= Decimal("0"):
        return Decimal("0.00")
    raw_pct = (exposure_krw_dec / nav_krw_dec) * Decimal("100")
    return raw_pct.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def judge_limit_status(
    ratio_pct_dec: Decimal,
    limit_pct_dec: Decimal | None,
) -> str:
    """
    판정 = 반올림한 비율 > 한도 → '초과', 그 외 → '준수'
    """
    if limit_pct_dec is None:
        return "한도미설정"
    rounded_limit = limit_pct_dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return "초과" if ratio_pct_dec > rounded_limit else "준수"


def _is_special_valuation(attr: FundAssetAttribution) -> bool:
    """오래된 평가(is_stale) 또는 대체 환율(is_fallback_fx) 플래그 여부를 반환합니다."""
    return bool(getattr(attr, "is_stale", False) or getattr(attr, "is_fallback_fx", False))


def _format_special_note(attr: FundAssetAttribution) -> str:
    """특이 평가 플래그가 있는 자산의 경고 사유 문자열을 만듭니다."""
    flags: list[str] = []
    if getattr(attr, "is_stale", False):
        flags.append("오래된평가")
    if getattr(attr, "is_fallback_fx", False):
        flags.append("대체환율")
    flag_prefix = "/".join(flags)
    note = (attr.valuation_note or "").strip()
    if note:
        return f"{attr.asset_code}[{flag_prefix}]: {note}"
    return f"{attr.asset_code}[{flag_prefix}]"


def _finalize_item(
    fund_code: str,
    fund_name: str,
    limit_code: str,
    limit_name: str,
    target_code: str,
    exposure_krw: Decimal,
    nav_krw: Decimal,
    limit_pct: Decimal | None,
    flagged_notes: list[str],
    warnings: list[str],
) -> LimitCheckResult:
    """익스포저와 NAV로 비율 및 준수/초과 여부를 계산하고 경고를 기록합니다."""
    ratio_pct = calc_limit_ratio_pct(exposure_krw, nav_krw)
    status = judge_limit_status(ratio_pct, limit_pct)

    if flagged_notes:
        warn_special_valuation_in_exposure(
            warnings, fund_code, limit_code, target_code, notes=flagged_notes
        )
    if status == "초과" and limit_pct is not None:
        warn_limit_breached(
            warnings=warnings,
            fund_code=fund_code,
            limit_code=limit_code,
            limit_name=limit_name,
            target_code=target_code,
            exposure_krw=exposure_krw,
            nav_krw=nav_krw,
            ratio_pct=ratio_pct,
            limit_pct=limit_pct,
        )

    return LimitCheckResult(
        fund_code=fund_code,
        fund_name=fund_name,
        limit_code=limit_code,
        limit_name=limit_name,
        target_code=target_code,
        exposure_krw_dec=exposure_krw,
        nav_krw_dec=nav_krw,
        ratio_pct_dec=ratio_pct,
        limit_pct_dec=limit_pct,
        status=status,
    )


def _evaluate_rule(
    rule: LimitRuleSpec,
    fund_code: str,
    fund_name: str,
    nav_krw: Decimal,
    attrs: list[FundAssetAttribution],
    meta_by_asset: dict[str, dict[str, Any]],
    warnings: list[str],
) -> list[LimitCheckResult]:
    """단일 한도 규칙을 적용해 1건 이상의 LimitCheckResult를 생성합니다."""
    filtered_attrs: list[tuple[FundAssetAttribution, dict[str, Any]]] = []
    for attr in attrs:
        meta = meta_by_asset.get(attr.asset_code, {})
        if rule.group_by == "차주그룹코드":
            raw_group = str(meta.get("차주그룹코드", "")).strip().upper()
            if not raw_group:
                warn_missing_borrower_group(warnings, fund_code, attr.asset_code, attr.asset_name)
        if matches_filters(attr, meta, rule.filters):
            filtered_attrs.append((attr, meta))

    # 1. 단일자산(L01 또는 집계기준=자산코드): 대상 기초자산 1건씩 개별 결과 산출
    if rule.group_by == "자산코드" or rule.limit_code == "L01":
        if rule.target_code and rule.target_code not in {
            "",
            "ALL",
            "전체",
            "*",
            "L01",
            "자산코드",
            "단일자산",
        }:
            matched = [
                (attr, meta)
                for attr, meta in filtered_attrs
                if attr.asset_code.strip().upper() == rule.target_code.strip().upper()
            ]
        else:
            matched = filtered_attrs

        return [
            _finalize_item(
                fund_code=fund_code,
                fund_name=fund_name,
                limit_code=rule.limit_code,
                limit_name=rule.limit_name,
                target_code=attr.asset_code,
                exposure_krw=attr.attributed_krw_dec,
                nav_krw=nav_krw,
                limit_pct=rule.limit_pct_dec,
                flagged_notes=[_format_special_note(attr)] if _is_special_valuation(attr) else [],
                warnings=warnings,
            )
            for attr, _ in sorted(matched, key=lambda item: item[0].asset_code)
        ]

    # 2. 그룹 집계 축(차주그룹코드, 자산유형, 통화): 대상 그룹별 합산 결과 산출
    if rule.group_by in {"차주그룹코드", "자산유형", "통화"} and rule.target_code in {
        "",
        "ALL",
        "전체",
        "*",
        "L02",
        "차주그룹코드",
        "동일차주그룹",
        "자산유형",
        "동일자산유형",
        "통화",
    }:
        grouped_sums: dict[str, Decimal] = {}
        grouped_flagged: dict[str, list[str]] = {}
        for attr, meta in filtered_attrs:
            if rule.group_by == "차주그룹코드":
                key = str(meta.get("차주그룹코드", "")).strip().upper() or "미분류"
            elif rule.group_by == "자산유형":
                key = str(meta.get("자산유형", "")).strip() or "미분류"
            else:
                key = str(meta.get("통화", "")).strip().upper() or "미분류"
            grouped_sums[key] = grouped_sums.get(key, Decimal("0")) + attr.attributed_krw_dec
            if _is_special_valuation(attr):
                grouped_flagged.setdefault(key, []).append(_format_special_note(attr))

        if not grouped_sums:
            return [
                _finalize_item(
                    fund_code=fund_code,
                    fund_name=fund_name,
                    limit_code=rule.limit_code,
                    limit_name=rule.limit_name,
                    target_code=rule.target_code or rule.group_by,
                    exposure_krw=Decimal("0"),
                    nav_krw=nav_krw,
                    limit_pct=rule.limit_pct_dec,
                    flagged_notes=[],
                    warnings=warnings,
                )
            ]

        return [
            _finalize_item(
                fund_code=fund_code,
                fund_name=fund_name,
                limit_code=rule.limit_code,
                limit_name=rule.limit_name,
                target_code=key,
                exposure_krw=grouped_sums[key],
                nav_krw=nav_krw,
                limit_pct=rule.limit_pct_dec,
                flagged_notes=grouped_flagged.get(key, []),
                warnings=warnings,
            )
            for key in sorted(grouped_sums.keys())
        ]

    # 3. 필터 조건 기반 합계(L03 부동산, L04 외화자산, 만기 1년 이내 대출 등): 대상 없으면 0
    total_exposure = sum(
        (attr.attributed_krw_dec for attr, _ in filtered_attrs),
        Decimal("0"),
    )
    flagged_notes = [
        _format_special_note(attr)
        for attr, _ in filtered_attrs
        if _is_special_valuation(attr)
    ]

    return [
        _finalize_item(
            fund_code=fund_code,
            fund_name=fund_name,
            limit_code=rule.limit_code,
            limit_name=rule.limit_name,
            target_code=rule.target_code,
            exposure_krw=total_exposure,
            nav_krw=nav_krw,
            limit_pct=rule.limit_pct_dec,
            flagged_notes=flagged_notes,
            warnings=warnings,
        )
    ]


def _check_fund_limits(
    nav_res: FundNavResult,
    meta_by_asset: dict[str, dict[str, Any]],
    rules_by_fund: dict[str, list[LimitRuleSpec]],
    warnings: list[str],
) -> list[LimitCheckResult]:
    """단일 펀드에 대해 07_한도기준.csv 기반 투자한도 규칙을 점검합니다."""
    fund_code = nav_res.fund_code
    fund_name = nav_res.fund_name
    nav_krw = nav_res.nav_krw_dec
    attrs: list[FundAssetAttribution] = nav_res.attributions

    if nav_krw <= Decimal("0"):
        warn_non_positive_nav(warnings, fund_code, nav_krw)

    fund_rules = rules_by_fund.get(fund_code, [])
    if not fund_rules:
        warn_missing_limit_rule(warnings, fund_code, "ALL", fund_code)
        return []

    items: list[LimitCheckResult] = []
    for rule in fund_rules:
        items.extend(
            _evaluate_rule(
                rule=rule,
                fund_code=fund_code,
                fund_name=fund_name,
                nav_krw=nav_krw,
                attrs=attrs,
                meta_by_asset=meta_by_asset,
                warnings=warnings,
            )
        )
    return items


def run_limit_check(
    nav_results: list[FundNavResult],
    data_dir: Path = Path("data"),
    assets_filename: str = "02_기초자산.csv",
    limits_filename: str = "07_한도기준.csv",
    as_of_date: date | None = None,
) -> tuple[list[LimitCheckResult], list[str]]:
    """
    F-03 메인 실행 함수: 07_한도기준.csv 규칙을 기준으로 펀드별 익스포저 집계 및 한도 준수 여부를 판정합니다.
    """
    base_dir = Path(data_dir)
    warnings: list[str] = []

    assets_df = load_assets(base_dir / assets_filename)
    limits_df = load_limits(base_dir / limits_filename)

    meta_by_asset = build_asset_meta_map(assets_df, as_of_date=as_of_date)
    rules = build_limit_rules(limits_df, warnings)

    rules_by_fund: dict[str, list[LimitRuleSpec]] = {}
    for rule in rules:
        rules_by_fund.setdefault(rule.fund_code, []).append(rule)

    results: list[LimitCheckResult] = []
    for nav_res in sorted(nav_results, key=lambda r: r.fund_code):
        results.extend(
            _check_fund_limits(
                nav_res=nav_res,
                meta_by_asset=meta_by_asset,
                rules_by_fund=rules_by_fund,
                warnings=warnings,
            )
        )

    return results, warnings