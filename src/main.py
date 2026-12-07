from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

from file_io.exporter import (
    save_result_asset_value_csv,
    save_result_fund_nav_csv,
    save_result_limit_check_csv,
    save_result_s01_nav_diff_csv,
)
from service.limit.limit_check import run_limit_check
from service.nav.nav import calculate_fund_navs
from service.s01.s01_nav_diff import run_s01_nav_comparison
from service.valuation.valuation import run_valuation

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = PROJECT_ROOT / "data"
DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "output"
DEFAULT_AS_OF_DATE = date(2026, 9, 30)
DEFAULT_PREV_DATE = date(2026, 6, 30)


def _append_log(log_lines: list[str], message: str = "") -> None:
    """콘솔에 출력하고 로그 버퍼에 동일한 줄을 기록합니다."""
    print(message)
    log_lines.append(message)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="펀드 평가·NAV·투자한도 점검 및 S-01 기준일/전분기 비교"
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="입력 CSV 폴더 경로 (미지정 시 기본 <프로젝트루트>/data)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="산출물 저장 루트 폴더 경로 (미지정 시 기본 <프로젝트루트>/output)",
    )
    parser.add_argument(
        "--as-of-date",
        type=date.fromisoformat,
        default=None,
        help="비교 대상 기준일 (YYYY-MM-DD, 미지정 시 기본 2026-09-30)",
    )
    parser.add_argument(
        "--prev-date",
        type=date.fromisoformat,
        default=None,
        help="전분기 기준일 (YYYY-MM-DD, 기본값: 2026-06-30)",
    )
    parser.add_argument(
        "--s01",
        action="store_true",
        help="S-01 비교 실행 (<output-dir>/S01/result_s01_nav_diff.csv 및 <output-dir>/run_log.txt 출력)",
    )
    return parser.parse_args()


def _resolve_output_dir(output_root: Path, as_of_date: date) -> Path:
    if as_of_date == DEFAULT_AS_OF_DATE:
        return output_root
    return output_root / as_of_date.isoformat()


def _run_core_pipeline(
    data_dir: Path,
    as_of_date: date,
    output_dir: Path,
    log_lines: list[str],
    save_files: bool = True,
    print_detail: bool = True,
) -> dict[str, list[str]]:
    output_asset_csv = output_dir / "result_asset_value.csv"
    output_nav_csv = output_dir / "result_fund_nav.csv"
    output_limit_csv = output_dir / "result_limit_check.csv"

    records, val_warnings = run_valuation(data_dir=data_dir, as_of_date=as_of_date)
    if save_files:
        saved_asset_count = save_result_asset_value_csv(records, output_asset_csv)
        _append_log(
            log_lines,
            f"[{as_of_date}] 저장 완료: {output_asset_csv} "
            f"(기록 {saved_asset_count}건 / 전체 {len(records)}건)",
        )

    nav_results, nav_warnings = calculate_fund_navs(
        valuation_records=records,
        data_dir=data_dir,
        as_of_date=as_of_date,
    )
    if save_files:
        saved_nav_count = save_result_fund_nav_csv(nav_results, output_nav_csv)
        _append_log(
            log_lines,
            f"[{as_of_date}] 저장 완료: {output_nav_csv} (기록 {saved_nav_count}건)",
        )

    limit_results, limit_warnings = run_limit_check(
        nav_results=nav_results,
        data_dir=data_dir,
        as_of_date=as_of_date,
    )
    if save_files:
        saved_limit_count = save_result_limit_check_csv(limit_results, output_limit_csv)
        _append_log(
            log_lines,
            f"[{as_of_date}] 저장 완료: {output_limit_csv} (기록 {saved_limit_count}건)",
        )

    if print_detail:
        for res in sorted(nav_results, key=lambda r: r.fund_code):
            _append_log(
                log_lines,
                f"[{as_of_date}][{res.fund_code}] {res.fund_name} | "
                f"기초자산귀속액={res.asset_sum_krw_dec}, "
                f"현금={res.cash_krw_dec}, "
                f"부채={res.debt_krw_dec}, "
                f"NAV={res.nav_krw_dec}",
            )
            for attr in res.attributions:
                _append_log(
                    log_lines,
                    f"  - {attr.asset_code} ({attr.asset_name}): "
                    f"원화평가액={attr.krw_amount_dec}, "
                    f"지분율={attr.share_pct_dec}%, "
                    f"펀드귀속액={attr.attributed_krw_dec}",
                )

    return {
        output_asset_csv.name: val_warnings,
        output_nav_csv.name: nav_warnings,
        output_limit_csv.name: limit_warnings,
    }


def _flush_warnings(
    log_lines: list[str],
    warnings_by_file: dict[str, list[str]],
) -> None:
    total_warnings = sum(len(v) for v in warnings_by_file.values())
    if not total_warnings:
        return

    _append_log(log_lines, "")
    _append_log(log_lines, f"[파일별 경고 요약: 총 {total_warnings}건]")
    for file_name, file_warnings in warnings_by_file.items():
        _append_log(log_lines, "")
        _append_log(log_lines, f"▶ {file_name} ({len(file_warnings)}건)")
        if not file_warnings:
            _append_log(log_lines, "   (경고 없음)")
            continue
        for w in file_warnings:
            _append_log(log_lines, f"   - {w}")


def _run_s01_only(
    data_dir: Path,
    output_root: Path,
    prev_date: date,
    curr_date: date,
) -> None:
    s01_dir = output_root / "S01"
    s01_dir.mkdir(parents=True, exist_ok=True)
    s01_output_csv = s01_dir / "result_s01_nav_diff.csv"

    output_root.mkdir(parents=True, exist_ok=True)
    s01_log_txt = output_root / "run_log.txt"

    log_lines: list[str] = []
    _append_log(
        log_lines,
        f"[S-01] 전분기({prev_date}) 기준 산출 및 기준일({curr_date}) 대비 비교",
    )

    diff_results, s01_warnings = run_s01_nav_comparison(
        data_dir=data_dir,
        prev_as_of_date=prev_date,
        curr_as_of_date=curr_date,
    )
    saved_s01_count = save_result_s01_nav_diff_csv(diff_results, s01_output_csv)
    _append_log(
        log_lines,
        f"저장 완료: {s01_output_csv} (기록 {saved_s01_count}건)",
    )

    for d in diff_results:
        rate_str = (
            f"{d.diff_rate_pct_dec:.2f}%"
            if d.diff_rate_pct_dec is not None
            else "산출불가"
        )
        top_desc = (
            f"{d.top_asset_code} ({d.top_asset_name}, {d.top_asset_diff_krw_dec:+,}원)"
            if d.top_asset_code
            else "없음"
        )
        _append_log(
            log_lines,
            f"  - [{d.fund_code}] {d.fund_name}: "
            f"전분기({d.prev_as_of_date}) {d.prev_nav_krw_dec}원 -> "
            f"기준일({d.curr_as_of_date}) {d.curr_nav_krw_dec}원 | "
            f"증감액={d.diff_krw_dec:+,}원 | "
            f"증감률={rate_str} | "
            f"최대기여자산={top_desc}",
        )

    _flush_warnings(log_lines, {s01_output_csv.name: s01_warnings})
    s01_log_txt.write_text("\n".join(log_lines) + "\n", encoding="utf-8")


def main() -> None:
    args = _parse_args()
    data_dir = args.data_dir if args.data_dir is not None else DEFAULT_DATA_DIR
    output_root = args.output_dir if args.output_dir is not None else DEFAULT_OUTPUT_DIR

    explicit_as_of = args.as_of_date is not None
    explicit_prev = args.prev_date is not None
    as_of_date = args.as_of_date or DEFAULT_AS_OF_DATE
    prev_date = args.prev_date or DEFAULT_PREV_DATE
    run_s01 = args.s01 or explicit_as_of or explicit_prev

    if run_s01:
        if as_of_date <= prev_date:
            output_root.mkdir(parents=True, exist_ok=True)
            s01_log_txt = output_root / "run_log.txt"
            log_lines: list[str] = []
            _append_log(
                log_lines,
                f"[경고] 기준일({as_of_date})이 전분기 기준일({prev_date})보다 같거나 이전입니다. "
                f"S-01 전분기 대비 비교를 실행하지 않습니다.",
            )
            s01_log_txt.write_text("\n".join(log_lines) + "\n", encoding="utf-8")
            return

        _run_s01_only(
            data_dir=data_dir,
            output_root=output_root,
            prev_date=prev_date,
            curr_date=as_of_date,
        )
        return

    log_lines = []
    output_dir = _resolve_output_dir(output_root, as_of_date)
    output_dir.mkdir(parents=True, exist_ok=True)

    warnings_by_file = _run_core_pipeline(
        data_dir=data_dir,
        as_of_date=as_of_date,
        output_dir=output_dir,
        log_lines=log_lines,
        save_files=True,
        print_detail=True,
    )
    _flush_warnings(log_lines, warnings_by_file)

    log_file_path = output_dir / "run_log.txt"
    log_file_path.write_text("\n".join(log_lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()