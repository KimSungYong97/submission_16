from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

from service.limit.limit_check import run_limit_check
from service.nav.nav import FundAssetAttribution, FundNavResult


def _write_csv(path: Path, content: str) -> None:
    path.write_text(content.strip() + "\n", encoding="utf-8-sig")


def _make_attr(
    fund_code: str,
    fund_name: str,
    asset_code: str,
    asset_name: str,
    attributed_krw: str,
    as_of: date,
) -> FundAssetAttribution:
    return FundAssetAttribution(
        fund_code=fund_code,
        fund_name=fund_name,
        asset_code=asset_code,
        asset_name=asset_name,
        eval_date=as_of,
        krw_amount_dec=Decimal(attributed_krw),
        share_pct_dec=Decimal("100"),
        attributed_krw_dec=Decimal(attributed_krw),
        valuation_note="",
    )


def test_limit_check_normal(tmp_path: Path) -> None:
    """정상: 한도 이내 자산은 '준수', 대상 자산이 없는 규칙은 익스포저 0 / 비율 0.00% '준수'"""
    as_of = date(2026, 9, 30)

    _write_csv(
        tmp_path / "02_기초자산.csv",
        """
자산코드,자산명,자산유형,통화,차주그룹코드,만기일
A01,국내채권,채권,KRW,G01,2028-12-31
""",
    )
    _write_csv(
        tmp_path / "07_한도기준.csv",
        """
펀드코드,한도구분,한도명,대상코드,집계기준,필터조건,한도비율
F01,L01,단일자산한도,전체,자산코드,,25
F01,L03,부동산한도,부동산,전체,자산유형==부동산,20
""",
    )

    nav_results = [
        FundNavResult(
            fund_code="F01",
            fund_name="정상펀드",
            as_of_date=as_of,
            asset_sum_krw_dec=Decimal("1500000"),
            cash_krw_dec=Decimal("8500000"),
            debt_krw_dec=Decimal("0"),
            nav_krw_dec=Decimal("10000000"),
            attributions=[
                _make_attr("F01", "정상펀드", "A01", "국내채권", "1500000", as_of),
            ],
        )
    ]

    results, warnings = run_limit_check(
        nav_results=nav_results,
        data_dir=tmp_path,
        as_of_date=as_of,
    )

    l01 = [r for r in results if r.limit_code == "L01"][0]
    l03 = [r for r in results if r.limit_code == "L03"][0]

    assert l01.ratio_pct_dec == Decimal("15.00")
    assert l01.status == "준수"

    assert l03.exposure_krw_dec == Decimal("0")
    assert l03.ratio_pct_dec == Decimal("0.00")
    assert l03.status == "준수"
    assert warnings == []


def test_limit_check_boundary(tmp_path: Path) -> None:
    """경계: 한도 동률(25.00%) 준수, 미세 초과(25.01%) 초과, 소수점 셋째 자리 ROUND_HALF_UP 반올림"""
    as_of = date(2026, 9, 30)

    _write_csv(
        tmp_path / "02_기초자산.csv",
        """
자산코드,자산명,자산유형,통화,차주그룹코드,만기일
B01,동률자산,채권,KRW,G01,2028-12-31
B02,초과자산,채권,KRW,G02,2028-12-31
B03,반올림자산,채권,KRW,G03,2028-12-31
""",
    )
    _write_csv(
        tmp_path / "07_한도기준.csv",
        """
펀드코드,한도구분,한도명,대상코드,집계기준,필터조건,한도비율
F01,L01,단일자산한도,전체,자산코드,,25
""",
    )

    # NAV = 10,000,000 기준:
    # - B01: 2,500,000 -> 25.00% ('준수')
    # - B02: 2,501,000 -> 25.01% ('초과')
    # - B03: 1,000,500 -> 10.005% -> ROUND_HALF_UP 적용 시 10.01% ('준수')
    nav_results = [
        FundNavResult(
            fund_code="F01",
            fund_name="경계펀드",
            as_of_date=as_of,
            asset_sum_krw_dec=Decimal("6001500"),
            cash_krw_dec=Decimal("3998500"),
            debt_krw_dec=Decimal("0"),
            nav_krw_dec=Decimal("10000000"),
            attributions=[
                _make_attr("F01", "경계펀드", "B01", "동률자산", "2500000", as_of),
                _make_attr("F01", "경계펀드", "B02", "초과자산", "2501000", as_of),
                _make_attr("F01", "경계펀드", "B03", "반올림자산", "1000500", as_of),
            ],
        )
    ]

    results, warnings = run_limit_check(
        nav_results=nav_results,
        data_dir=tmp_path,
        as_of_date=as_of,
    )

    by_target = {r.target_code: r for r in results}
    assert by_target["B01"].ratio_pct_dec == Decimal("25.00")
    assert by_target["B01"].status == "준수"

    assert by_target["B02"].ratio_pct_dec == Decimal("25.01")
    assert by_target["B02"].status == "초과"

    assert by_target["B03"].ratio_pct_dec == Decimal("10.01")
    assert by_target["B03"].status == "준수"

    assert any("B02" in w for w in warnings)


def test_limit_check_exception(tmp_path: Path) -> None:
    """예외: NAV 0 이하, 차주그룹코드 누락, 한도 규칙 미존재 펀드 경고 기록"""
    as_of = date(2026, 9, 30)

    _write_csv(
        tmp_path / "02_기초자산.csv",
        """
자산코드,자산명,자산유형,통화,차주그룹코드,만기일
E01,그룹누락자산,채권,KRW,,2028-12-31
""",
    )
    _write_csv(
        tmp_path / "07_한도기준.csv",
        """
펀드코드,한도구분,한도명,대상코드,집계기준,필터조건,한도비율
F01,L02,차주그룹한도,전체,차주그룹코드,,30
""",
    )

    nav_results = [
        FundNavResult(
            fund_code="F01",
            fund_name="음수NAV펀드",
            as_of_date=as_of,
            asset_sum_krw_dec=Decimal("100000"),
            cash_krw_dec=Decimal("0"),
            debt_krw_dec=Decimal("500000"),
            nav_krw_dec=Decimal("-400000"),
            attributions=[
                _make_attr("F01", "음수NAV펀드", "E01", "그룹누락자산", "100000", as_of),
            ],
        ),
        FundNavResult(
            fund_code="F02",
            fund_name="한도규칙없음펀드",
            as_of_date=as_of,
            asset_sum_krw_dec=Decimal("1000000"),
            cash_krw_dec=Decimal("0"),
            debt_krw_dec=Decimal("0"),
            nav_krw_dec=Decimal("1000000"),
            attributions=[],
        ),
    ]

    results, warnings = run_limit_check(
        nav_results=nav_results,
        data_dir=tmp_path,
        as_of_date=as_of,
    )

    f01_rows = [r for r in results if r.fund_code == "F01"]
    f02_rows = [r for r in results if r.fund_code == "F02"]

    assert len(f01_rows) == 1
    assert f01_rows[0].ratio_pct_dec == Decimal("0.00")
    assert f02_rows == []
    assert len(warnings) >= 3