from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

from service.s01.s01_nav_diff import calc_nav_diff_rate_pct, run_s01_nav_comparison


def _write_csv(path: Path, content: str) -> None:
    path.write_text(content.strip() + "\n", encoding="utf-8-sig")


def test_s01_normal(tmp_path: Path) -> None:
    """정상: 전분기(06-30) 대비 당분기(09-30) NAV 증감액·증감률 및 최대 기여 자산 산출"""
    _write_csv(
        tmp_path / "01_펀드.csv",
        """
펀드코드,펀드명,펀드유형,설정일,상태
F01,감마펀드,인프라,2024-01-01,운용
F02,보조펀드,부동산,2024-01-01,운용
""",
    )
    _write_csv(
        tmp_path / "02_기초자산.csv",
        """
자산코드,자산명,자산유형,통화,차주그룹코드,차주그룹명,만기일,상태
A01,국내국채,채권,KRW,G01,국채그룹,2028-12-31,정상
A02,해외주식,주식,USD,G02,해외그룹,,정상
""",
    )
    _write_csv(
        tmp_path / "03_보유내역.csv",
        """
펀드코드,자산코드,지분율,취득일
F01,A01,100,2024-03-01
F01,A02,50,2024-03-01
F02,A02,50,2024-03-01
""",
    )
    _write_csv(
        tmp_path / "04_평가이력.csv",
        """
평가기준일,자산코드,통화,평가금액
2026-06-30,A01,KRW,1000000
2026-06-30,A02,USD,1000
2026-09-30,A01,KRW,1200000
2026-09-30,A02,USD,2000
""",
    )
    _write_csv(
        tmp_path / "05_환율.csv",
        """
기준일,통화,매매기준율
2026-06-30,KRW,1
2026-06-30,USD,1000
2026-09-30,KRW,1
2026-09-30,USD,1000
""",
    )
    _write_csv(
        tmp_path / "06_펀드현금부채.csv",
        """
기준일,펀드코드,현금,부채
2026-06-30,F01,500000,0
2026-06-30,F02,0,0
2026-09-30,F01,500000,0
2026-09-30,F02,0,0
""",
    )

    results, warnings = run_s01_nav_comparison(
        data_dir=tmp_path,
        prev_as_of_date=date(2026, 6, 30),
        curr_as_of_date=date(2026, 9, 30),
    )

    by_fund = {r.fund_code: r for r in results}
    res = by_fund["F01"]
    assert res.prev_nav_krw_dec == Decimal("2000000")
    assert res.curr_nav_krw_dec == Decimal("2700000")
    assert res.diff_krw_dec == Decimal("700000")
    assert res.diff_rate_pct_dec == Decimal("35.00")
    assert res.top_asset_code == "A02"
    assert res.top_asset_diff_krw_dec == Decimal("500000")
    assert warnings == []


def test_s01_boundary(tmp_path: Path) -> None:
    """경계: 자산 귀속액 변동이 0일 때 처리 및 증감률 소수점 셋째 자리 반올림"""
    assert calc_nav_diff_rate_pct(Decimal("10005"), Decimal("3000000")) == Decimal("0.33")
    assert calc_nav_diff_rate_pct(Decimal("15005"), Decimal("3000000")) == Decimal("0.50")

    _write_csv(
        tmp_path / "01_펀드.csv",
        """
펀드코드,펀드명,펀드유형,설정일,상태
F01,무변동펀드,인프라,2024-01-01,운용
""",
    )
    _write_csv(
        tmp_path / "02_기초자산.csv",
        """
자산코드,자산명,자산유형,통화,차주그룹코드,차주그룹명,만기일,상태
B01,고정채권,채권,KRW,G01,채권그룹,2028-12-31,정상
""",
    )
    _write_csv(
        tmp_path / "03_보유내역.csv",
        """
펀드코드,자산코드,지분율,취득일
F01,B01,100,2024-01-15
""",
    )
    _write_csv(
        tmp_path / "04_평가이력.csv",
        """
평가기준일,자산코드,통화,평가금액
2026-06-30,B01,KRW,1000000
2026-09-30,B01,KRW,1000000
""",
    )
    _write_csv(
        tmp_path / "05_환율.csv",
        """
기준일,통화,매매기준율
2026-06-30,KRW,1
2026-09-30,KRW,1
""",
    )
    _write_csv(
        tmp_path / "06_펀드현금부채.csv",
        """
기준일,펀드코드,현금,부채
2026-06-30,F01,0,0
2026-09-30,F01,0,0
""",
    )

    results, warnings = run_s01_nav_comparison(
        data_dir=tmp_path,
        prev_as_of_date=date(2026, 6, 30),
        curr_as_of_date=date(2026, 9, 30),
    )

    assert len(results) == 1
    assert results[0].diff_krw_dec == Decimal("0")
    assert results[0].diff_rate_pct_dec == Decimal("0.00")
    assert results[0].top_asset_code == ""
    assert results[0].top_asset_name == "없음"
    assert results[0].top_asset_diff_krw_dec == Decimal("0")
    assert any("F01" in w for w in warnings)


def test_s01_exception_and_as_of_filters(tmp_path: Path) -> None:
    """예외 및 기준일 필터링: 전분기 0/음수 NAV, 기준일 이후 취득/설정 제외 검증"""
    assert calc_nav_diff_rate_pct(Decimal("500000"), Decimal("0")) is None
    assert calc_nav_diff_rate_pct(Decimal("50000"), Decimal("-100000")) == Decimal("50.00")
    assert calc_nav_diff_rate_pct(Decimal("-60000"), Decimal("-100000")) == Decimal("-60.00")

    _write_csv(
        tmp_path / "01_펀드.csv",
        """
펀드코드,펀드명,펀드유형,설정일,상태
F01,초기제로펀드,인프라,2024-01-01,운용
F02,음수전분기펀드,부동산,2024-01-01,운용
F03,후기설정펀드,인프라,2026-10-01,운용
""",
    )
    _write_csv(
        tmp_path / "02_기초자산.csv",
        """
자산코드,자산명,자산유형,통화,차주그룹코드,차주그룹명,만기일,상태
E01,신규채권,채권,KRW,G01,채권그룹,2028-12-31,정상
E02,후기취득자산,채권,KRW,G01,채권그룹,2028-12-31,정상
""",
    )
    _write_csv(
        tmp_path / "03_보유내역.csv",
        """
펀드코드,자산코드,지분율,취득일
F01,E01,100,2026-08-01
F01,E02,100,2026-10-15
""",
    )
    _write_csv(
        tmp_path / "04_평가이력.csv",
        """
평가기준일,자산코드,통화,평가금액
2026-09-30,E01,KRW,1000000
2026-09-30,E02,KRW,5000000
""",
    )
    _write_csv(
        tmp_path / "05_환율.csv",
        """
기준일,통화,매매기준율
2026-09-30,KRW,1
""",
    )
    _write_csv(
        tmp_path / "06_펀드현금부채.csv",
        """
기준일,펀드코드,현금,부채
2026-06-30,F01,0,0
2026-09-30,F01,0,0
2026-06-30,F02,0,100000
2026-09-30,F02,0,0
2026-09-30,F03,1000000,0
""",
    )

    results, warnings = run_s01_nav_comparison(
        data_dir=tmp_path,
        prev_as_of_date=date(2026, 6, 30),
        curr_as_of_date=date(2026, 9, 30),
    )

    by_fund = {r.fund_code: r for r in results}

    # F01: 06-30에는 E01 취득일(2026-08-01) 이전이므로 제외 -> prev_nav 0, 09-30에는 E01 반영(E02는 10-15 취득이라 제외) -> curr_nav 1,000,000
    f01 = by_fund["F01"]
    assert f01.prev_nav_krw_dec == Decimal("0")
    assert f01.curr_nav_krw_dec == Decimal("1000000")
    assert f01.diff_krw_dec == Decimal("1000000")
    assert f01.diff_rate_pct_dec is None
    assert any("F01" in w and "산출불가" in w for w in warnings)
    assert any("E02" in w and "취득일" in w for w in warnings)

    # F02: 전분기 NAV -100,000 -> 당분기 NAV 0
    f02 = by_fund["F02"]
    assert f02.prev_nav_krw_dec == Decimal("-100000")
    assert f02.curr_nav_krw_dec == Decimal("0")
    assert f02.diff_krw_dec == Decimal("100000")
    assert f02.diff_rate_pct_dec == Decimal("100.00")
    assert any("F02" in w and "음수기준" in w for w in warnings)

    # F03: 설정일(2026-10-01)이 기준일(2026-09-30)보다 늦어 제외
    assert "F03" not in by_fund
    assert any("F03" in w and "설정일" in w for w in warnings)