from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from service.nav.nav import FundAssetAttribution, FundNavResult, calculate_fund_navs
from service.s01.s01_audit import (
    warn_missing_period_fund,
    warn_negative_prev_nav,
    warn_no_asset_contribution_change,
    warn_zero_or_negative_prev_nav,
)
from service.valuation.valuation import run_valuation


@dataclass
class FundNavDiffResult:
    """펀드별 전분기(06-30) 대비 당분기(09-30) NAV 변동 및 최대 기여 자산 결과"""

    fund_code: str
    fund_name: str
    prev_as_of_date: date
    curr_as_of_date: date
    prev_nav_krw_dec: Decimal
    curr_nav_krw_dec: Decimal
    diff_krw_dec: Decimal
    diff_rate_pct_dec: Decimal | None
    top_asset_code: str
    top_asset_name: str
    top_asset_diff_krw_dec: Decimal


def calc_nav_diff_rate_pct(
    diff_krw_dec: Decimal,
    prev_nav_krw_dec: Decimal,
) -> Decimal | None:
    """
    전분기 NAV 대비 증감률(%)을 계산합니다.
    - prev > 0: (당분기 NAV - 전분기 NAV) ÷ 전분기 NAV × 100
    - prev < 0: (당분기 NAV - 전분기 NAV) ÷ |전분기 NAV| × 100
    - prev == 0: 0으로 나눌 수 없으므로 None 반환
    소수점 셋째 자리 반올림 -> 소수점 둘째 자리(0.01, ROUND_HALF_UP).
    """
    if prev_nav_krw_dec == Decimal("0"):
        return None
    denom = abs(prev_nav_krw_dec) if prev_nav_krw_dec < Decimal("0") else prev_nav_krw_dec
    raw_pct = (diff_krw_dec / denom) * Decimal("100")
    return raw_pct.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _find_top_contributing_asset(
    prev_attrs: list[FundAssetAttribution],
    curr_attrs: list[FundAssetAttribution],
) -> tuple[str, str, Decimal]:
    """
    두 시점의 펀드귀속액을 비교해 변화량(|당분기 - 전분기|)이 가장 큰 기초자산 1건을 반환합니다.
    반환: (자산코드, 자산명, 귀속액_증감액)
    """
    prev_map: dict[str, tuple[str, Decimal]] = {}
    for item in prev_attrs:
        code = item.asset_code.strip().upper()
        prev_val = prev_map.get(code, (item.asset_name, Decimal("0")))[1] + item.attributed_krw_dec
        prev_map[code] = (item.asset_name, prev_val)

    curr_map: dict[str, tuple[str, Decimal]] = {}
    for item in curr_attrs:
        code = item.asset_code.strip().upper()
        curr_val = curr_map.get(code, (item.asset_name, Decimal("0")))[1] + item.attributed_krw_dec
        curr_map[code] = (item.asset_name, curr_val)

    all_codes = sorted(set(prev_map.keys()) | set(curr_map.keys()))
    best_code = ""
    best_name = "없음"
    best_diff = Decimal("0")
    best_abs = Decimal("-1")

    for code in all_codes:
        prev_name, prev_amt = prev_map.get(code, ("", Decimal("0")))
        curr_name, curr_amt = curr_map.get(code, ("", Decimal("0")))
        diff_amt = curr_amt - prev_amt
        abs_diff = abs(diff_amt)

        if abs_diff > best_abs:
            best_abs = abs_diff
            best_diff = diff_amt
            best_code = code
            best_name = curr_name or prev_name

    if not best_code or best_abs == Decimal("0"):
        return "", "없음", Decimal("0")

    return best_code, best_name, best_diff


def run_s01_nav_comparison(
    data_dir: Path = Path("data"),
    prev_as_of_date: date = date(2026, 6, 30),
    curr_as_of_date: date = date(2026, 9, 30),
) -> tuple[list[FundNavDiffResult], list[str]]:
    """
    S-01 실행 함수: 전분기(2026-06-30)와 당분기(2026-09-30)의 펀드 NAV를 산출하고
    펀드별 증감액·증감률·최대 기여 기초자산 1건을 계산합니다.
    """
    base_dir = Path(data_dir)
    warnings: list[str] = []

    prev_records, prev_val_warn = run_valuation(data_dir=base_dir, as_of_date=prev_as_of_date)
    prev_navs, prev_nav_warn = calculate_fund_navs(
        valuation_records=prev_records,
        data_dir=base_dir,
        as_of_date=prev_as_of_date,
    )

    curr_records, curr_val_warn = run_valuation(data_dir=base_dir, as_of_date=curr_as_of_date)
    curr_navs, curr_nav_warn = calculate_fund_navs(
        valuation_records=curr_records,
        data_dir=base_dir,
        as_of_date=curr_as_of_date,
    )

    for w in prev_val_warn:
        warnings.append(f"[{prev_as_of_date} 평가] {w}")
    for w in prev_nav_warn:
        warnings.append(f"[{prev_as_of_date} NAV] {w}")
    for w in curr_val_warn:
        warnings.append(f"[{curr_as_of_date} 평가] {w}")
    for w in curr_nav_warn:
        warnings.append(f"[{curr_as_of_date} NAV] {w}")

    prev_by_fund: dict[str, FundNavResult] = {r.fund_code: r for r in prev_navs}
    curr_by_fund: dict[str, FundNavResult] = {r.fund_code: r for r in curr_navs}
    all_fund_codes = sorted(set(prev_by_fund.keys()) | set(curr_by_fund.keys()))

    results: list[FundNavDiffResult] = []
    for f_code in all_fund_codes:
        prev_res = prev_by_fund.get(f_code)
        curr_res = curr_by_fund.get(f_code)

        warn_missing_period_fund(
            warnings=warnings,
            fund_code=f_code,
            prev_as_of_date=prev_as_of_date,
            curr_as_of_date=curr_as_of_date,
            has_prev=prev_res is not None,
            has_curr=curr_res is not None,
        )

        fund_name = (
            (curr_res.fund_name if curr_res else "")
            or (prev_res.fund_name if prev_res else "")
        )
        prev_nav = prev_res.nav_krw_dec if prev_res else Decimal("0")
        curr_nav = curr_res.nav_krw_dec if curr_res else Decimal("0")
        diff_nav = curr_nav - prev_nav
        diff_rate = calc_nav_diff_rate_pct(diff_nav, prev_nav)

        if prev_nav == Decimal("0"):
            warn_zero_or_negative_prev_nav(warnings, f_code, prev_as_of_date, prev_nav)
        elif prev_nav < Decimal("0"):
            warn_negative_prev_nav(warnings, f_code, prev_as_of_date, prev_nav)

        top_code, top_name, top_diff = _find_top_contributing_asset(
            prev_attrs=prev_res.attributions if prev_res else [],
            curr_attrs=curr_res.attributions if curr_res else [],
        )
        if not top_code:
            warn_no_asset_contribution_change(
                warnings, f_code, prev_as_of_date, curr_as_of_date
            )

        results.append(
            FundNavDiffResult(
                fund_code=f_code,
                fund_name=fund_name,
                prev_as_of_date=prev_as_of_date,
                curr_as_of_date=curr_as_of_date,
                prev_nav_krw_dec=prev_nav,
                curr_nav_krw_dec=curr_nav,
                diff_krw_dec=diff_nav,
                diff_rate_pct_dec=diff_rate,
                top_asset_code=top_code,
                top_asset_name=top_name,
                top_asset_diff_krw_dec=top_diff,
            )
        )

    return results, warnings