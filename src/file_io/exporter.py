from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

import pandas as pd

from service.limit.limit_check import LimitCheckResult
from service.nav.nav import FundNavResult
from service.s01.s01_nav_diff import FundNavDiffResult
from service.valuation.valuation import ValuationRecord


def _format_fx_rate(fx_rate: Decimal | None) -> str:
    """적용환율을 소수점 둘째 자리 문자열로 포맷합니다(KRW -> 1.00, 누락 시 빈칸)."""
    if fx_rate is None:
        return ""
    return f"{fx_rate.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):.2f}"


def _format_amount(amount: Decimal | None) -> str:
    """금액을 문자열로 포맷합니다(누락 시 빈칸)."""
    if amount is None:
        return ""
    return str(amount)


def _format_pct_two_decimals(val: Decimal | None) -> str:
    """비율·한도를 소수점 셋째 자리 반올림 기준 둘째 자리 문자열로 포맷합니다."""
    if val is None:
        return ""
    return f"{val.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):.2f}"


def _resolve_target_label(item: LimitCheckResult) -> str:
    """한도 규칙에서 산출된 대상 라벨을 그대로 반환합니다."""
    target = (item.target_code or "").strip()
    if target:
        return target
    return (item.limit_name or "").strip()


def _normalize_judgment(status: str) -> str:
    """판정 값을 '초과' 또는 '준수'로 통일합니다."""
    return "초과" if status == "초과" else "준수"


def save_result_asset_value_csv(
    records: list[ValuationRecord],
    output_path: Path,
) -> int:
    """
    상환완료·평가불가 자산을 제외하고 자산코드 오름차순으로 result_asset_value.csv를 저장합니다.
    기준일 환율 또는 통화 환율 누락 자산은 평가금액까지만 적고 적용환율·원화평가액은 비웁니다.
    """
    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    target_records = [
        rec
        for rec in records
        if rec.status != "상환완료"
        and rec.eval_date is not None
        and rec.eval_amount_dec is not None
    ]
    target_records.sort(key=lambda r: r.asset_code)

    rows = [
        {
            "자산코드": rec.asset_code,
            "적용평가일": rec.eval_date.isoformat(),
            "통화": rec.currency,
            "평가금액": _format_amount(rec.eval_amount_dec),
            "적용환율": _format_fx_rate(rec.fx_rate_dec),
            "원화평가액": _format_amount(rec.krw_amount_dec),
        }
        for rec in target_records
    ]

    columns = [
        "자산코드",
        "적용평가일",
        "통화",
        "평가금액",
        "적용환율",
        "원화평가액",
    ]
    df = pd.DataFrame(rows, columns=columns)
    df.to_csv(out_path, index=False, encoding="utf-8-sig")
    return len(target_records)


def save_result_asset_value_to_dir(
    records: list[ValuationRecord],
    output_dir: Path,
    filename: str = "result_asset_value.csv",
) -> Path:
    """출력 폴더(output_dir)와 파일명을 받아 평가 결과 CSV를 저장하고 경로를 반환합니다."""
    target_path = Path(output_dir) / filename
    save_result_asset_value_csv(records, target_path)
    return target_path


def save_result_fund_nav_csv(
    nav_results: list[FundNavResult],
    output_path: Path,
) -> int:
    """
    펀드코드 오름차순으로 result_fund_nav.csv를 저장합니다.
    헤더: 펀드코드,기초자산귀속액,현금,부채,NAV
    """
    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    sorted_results = sorted(nav_results, key=lambda r: r.fund_code)

    rows = [
        {
            "펀드코드": res.fund_code,
            "기초자산귀속액": _format_amount(res.asset_sum_krw_dec),
            "현금": _format_amount(res.cash_krw_dec),
            "부채": _format_amount(res.debt_krw_dec),
            "NAV": _format_amount(res.nav_krw_dec),
        }
        for res in sorted_results
    ]

    columns = ["펀드코드", "기초자산귀속액", "현금", "부채", "NAV"]
    df = pd.DataFrame(rows, columns=columns)
    df.to_csv(out_path, index=False, encoding="utf-8-sig")
    return len(sorted_results)


def save_result_fund_nav_to_dir(
    nav_results: list[FundNavResult],
    output_dir: Path,
    filename: str = "result_fund_nav.csv",
) -> Path:
    """출력 폴더(output_dir)와 파일명을 받아 펀드 NAV CSV를 저장하고 경로를 반환합니다."""
    target_path = Path(output_dir) / filename
    save_result_fund_nav_csv(nav_results, target_path)
    return target_path


def save_result_limit_check_csv(
    limit_results: list[LimitCheckResult],
    output_path: Path,
) -> int:
    """
    펀드코드 -> 한도구분 -> 대상 오름차순으로 result_limit_check.csv를 저장합니다.
    헤더: 펀드코드,한도구분,대상,익스포저,비율,한도,판정
- L01·L02는 해당 펀드가 보유한 항목만 포함
- 대상은 한도 규칙에서 산출된 target_code(또는 limit_name)를 그대로 사용
- 비율·한도는 소수점 둘째 자리, 판정은 '준수'/'초과'
    """
    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    filtered_items: list[tuple[str, str, str, LimitCheckResult]] = []
    for item in limit_results:
        l_code = (item.limit_code or "").strip().upper()
        target_label = _resolve_target_label(item)

        # L01·L02는 해당 펀드가 실제 보유/귀속한 대상만 출력
        if l_code in {"L01", "L02"} and (
            item.exposure_krw_dec is None or item.exposure_krw_dec <= Decimal("0")
        ):
            continue

        filtered_items.append((item.fund_code, l_code, target_label, item))

    filtered_items.sort(key=lambda x: (x[0], x[1], x[2]))

    rows = [
        {
            "펀드코드": fund_code,
            "한도구분": l_code,
            "대상": target_label,
            "익스포저": _format_amount(item.exposure_krw_dec),
            "비율": _format_pct_two_decimals(item.ratio_pct_dec),
            "한도": _format_pct_two_decimals(item.limit_pct_dec),
            "판정": _normalize_judgment(item.status),
        }
        for fund_code, l_code, target_label, item in filtered_items
    ]

    columns = ["펀드코드", "한도구분", "대상", "익스포저", "비율", "한도", "판정"]
    df = pd.DataFrame(rows, columns=columns)
    df.to_csv(out_path, index=False, encoding="utf-8-sig")
    return len(rows)


def save_result_limit_check_to_dir(
    limit_results: list[LimitCheckResult],
    output_dir: Path,
    filename: str = "result_limit_check.csv",
) -> Path:
    """출력 폴더(output_dir)와 파일명을 받아 한도 점검 CSV를 저장하고 경로를 반환합니다."""
    target_path = Path(output_dir) / filename
    save_result_limit_check_csv(limit_results, target_path)
    return target_path


def save_result_s01_nav_diff_csv(
    diff_results: list[FundNavDiffResult],
    output_path: Path,
) -> int:
    """
    펀드코드 오름차순으로 S-01 전분기 대비 NAV 변동 및 최대 기여 기초자산 1건 결과를 저장합니다.
    """
    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    sorted_results = sorted(diff_results, key=lambda r: r.fund_code)

    rows = [
        {
            "펀드코드": res.fund_code,
            "펀드명": res.fund_name,
            "전분기NAV": _format_amount(res.prev_nav_krw_dec),
            "당분기NAV": _format_amount(res.curr_nav_krw_dec),
            "NAV증감액": _format_amount(res.diff_krw_dec),
            "NAV증감률": _format_pct_two_decimals(res.diff_rate_pct_dec),
            "최대기여자산코드": res.top_asset_code,
            "최대기여자산명": res.top_asset_name,
            "최대기여자산증감액": _format_amount(res.top_asset_diff_krw_dec),
        }
        for res in sorted_results
    ]

    columns = [
        "펀드코드",
        "펀드명",
        "전분기NAV",
        "당분기NAV",
        "NAV증감액",
        "NAV증감률",
        "최대기여자산코드",
        "최대기여자산명",
        "최대기여자산증감액",
    ]
    df = pd.DataFrame(rows, columns=columns)
    df.to_csv(out_path, index=False, encoding="utf-8-sig")
    return len(rows)


def save_result_s01_nav_diff_to_dir(
    diff_results: list[FundNavDiffResult],
    output_dir: Path,
    filename: str = "result_s01_nav_diff.csv",
) -> Path:
    """출력 폴더(output_dir)와 파일명을 받아 S-01 비교 CSV를 저장하고 경로를 반환합니다."""
    target_path = Path(output_dir) / filename
    save_result_s01_nav_diff_csv(diff_results, target_path)
    return target_path