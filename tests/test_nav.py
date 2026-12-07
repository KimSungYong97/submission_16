from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

from service.nav.nav import calculate_fund_navs
from service.valuation.valuation_selector import ValuationRecord


def _write_csv(path: Path, content: str) -> None:
    path.write_text(content.strip() + "\n", encoding="utf-8-sig")


def test_nav_normal(tmp_path: Path) -> None:
    """정상: 지분율 합계 100% 정합성 충족 상태에서 귀속액 합산 및 현금·부채 반영 NAV 산출"""
    as_of = date(2026, 9, 30)

    _write_csv(
        tmp_path / "01_펀드.csv",
        """
펀드코드,펀드명,펀드유형,설정일,상태
F01,테스트펀드,인프라,2024-01-01,운용
F02,보조펀드,부동산,2024-01-01,운용
""",
    )
    _write_csv(
        tmp_path / "02_기초자산.csv",
        """
자산코드,자산명,자산유형,통화,차주그룹코드,차주그룹명,만기일,상태
A01,국내채권,채권,KRW,G01,채권그룹,2028-12-31,정상
A02,해외주식,주식,USD,G02,해외그룹,,정상
""",
    )
    _write_csv(
        tmp_path / "03_보유내역.csv",
        """
펀드코드,자산코드,지분율,취득일
F01,A01,100,2024-03-01
F01,A02,33.33,2024-03-01
F02,A02,66.67,2024-03-01
""",
    )
    _write_csv(
        tmp_path / "06_펀드현금부채.csv",
        """
기준일,펀드코드,현금,부채
2026-09-30,F01,500000,200000
2026-09-30,F02,0,0
""",
    )

    valuation_records = [
        ValuationRecord(
            asset_code="A01",
            asset_name="국내채권",
            asset_type="채권",
            currency="KRW",
            status="정상",
            included_in_nav=True,
            note="",
            eval_date=as_of,
            eval_amount_dec=Decimal("1000000"),
            fx_rate_dec=Decimal("1"),
            krw_amount_dec=Decimal("1000000"),
            is_stale=False,
            is_fallback_fx=False,
        ),
        ValuationRecord(
            asset_code="A02",
            asset_name="해외주식",
            asset_type="주식",
            currency="USD",
            status="정상",
            included_in_nav=True,
            note="",
            eval_date=as_of,
            eval_amount_dec=Decimal("10000"),
            fx_rate_dec=Decimal("1350"),
            krw_amount_dec=Decimal("13500000"),
            is_stale=False,
            is_fallback_fx=False,
        ),
    ]

    results, warnings = calculate_fund_navs(
        valuation_records=valuation_records,
        data_dir=tmp_path,
        as_of_date=as_of,
    )

    by_fund = {r.fund_code: r for r in results}
    assert set(by_fund.keys()) == {"F01", "F02"}

    res = by_fund["F01"]
    assert res.fund_code == "F01"
    # A01: 1,000,000 * 100 / 100 = 1,000,000
    # A02: 13,500,000 * 33.33 / 100 = 4,499,550
    # asset_sum = 5,499,550 / NAV = 5,499,550 + 500,000 - 200,000 = 5,799,550
    assert res.asset_sum_krw_dec == Decimal("5499550")
    assert res.cash_krw_dec == Decimal("500000")
    assert res.debt_krw_dec == Decimal("200000")
    assert res.nav_krw_dec == Decimal("5799550")
    assert warnings == []


def test_nav_boundary(tmp_path: Path) -> None:
    """경계: 귀속액 원 미만 절사(ROUND_DOWN) 및 지분율 합계 100% 미달 경고"""
    as_of = date(2026, 9, 30)

    _write_csv(
        tmp_path / "01_펀드.csv",
        """
펀드코드,펀드명,펀드유형,설정일,상태
F01,경계펀드,인프라,2024-01-01,운용
""",
    )
    _write_csv(
        tmp_path / "02_기초자산.csv",
        """
자산코드,자산명,자산유형,통화,차주그룹코드,차주그룹명,만기일,상태
B01,절사테스트자산,채권,KRW,G01,채권그룹,2027-12-31,정상
""",
    )
    _write_csv(
        tmp_path / "03_보유내역.csv",
        """
펀드코드,자산코드,지분율,취득일
F01,B01,33.333,2024-02-01
""",
    )
    _write_csv(
        tmp_path / "06_펀드현금부채.csv",
        """
기준일,펀드코드,현금,부채
2026-09-30,F01,0,0
""",
    )

    valuation_records = [
        ValuationRecord(
            asset_code="B01",
            asset_name="절사테스트자산",
            asset_type="채권",
            currency="KRW",
            status="정상",
            included_in_nav=True,
            note="",
            eval_date=as_of,
            eval_amount_dec=Decimal("10001"),
            fx_rate_dec=Decimal("1"),
            krw_amount_dec=Decimal("10001"),
            is_stale=False,
            is_fallback_fx=False,
        ),
    ]

    results, warnings = calculate_fund_navs(
        valuation_records=valuation_records,
        data_dir=tmp_path,
        as_of_date=as_of,
    )

    # 10001 * 33.333 / 100 = 3333.6333 -> ROUND_DOWN 시 3333
    assert len(results) == 1
    assert results[0].asset_sum_krw_dec == Decimal("3333")
    assert results[0].nav_krw_dec == Decimal("3333")
    assert len(warnings) >= 1


def test_nav_exception(tmp_path: Path) -> None:
    """예외: 상환완료 자산 제외, 기준일 이후 취득 제외, 음수 지분율 및 미존재 자산 경고 기록"""
    as_of = date(2026, 9, 30)

    _write_csv(
        tmp_path / "01_펀드.csv",
        """
펀드코드,펀드명,펀드유형,설정일,상태
F01,예외펀드,인프라,2024-01-01,운용
""",
    )
    _write_csv(
        tmp_path / "02_기초자산.csv",
        """
자산코드,자산명,자산유형,통화,차주그룹코드,차주그룹명,만기일,상태
E01,상환완료자산,채권,KRW,G01,채권그룹,2025-01-01,상환완료
E02,후기취득자산,채권,KRW,G01,채권그룹,2028-12-31,정상
""",
    )
    _write_csv(
        tmp_path / "03_보유내역.csv",
        """
펀드코드,자산코드,지분율,취득일
F01,E01,50,2024-01-10
F01,E02,100,2026-10-15
F01,E01,-10,2024-01-10
F01,A999,20,2024-01-10
""",
    )
    _write_csv(
        tmp_path / "06_펀드현금부채.csv",
        """
기준일,펀드코드,현금,부채
2026-09-30,F01,100000,0
""",
    )

    valuation_records = [
        ValuationRecord(
            asset_code="E01",
            asset_name="상환완료자산",
            asset_type="채권",
            currency="KRW",
            status="상환완료",
            included_in_nav=False,
            note="",
            eval_date=None,
            eval_amount_dec=None,
            fx_rate_dec=None,
            krw_amount_dec=None,
            is_stale=False,
            is_fallback_fx=False,
        ),
        ValuationRecord(
            asset_code="E02",
            asset_name="후기취득자산",
            asset_type="채권",
            currency="KRW",
            status="정상",
            included_in_nav=True,
            note="",
            eval_date=as_of,
            eval_amount_dec=Decimal("500000"),
            fx_rate_dec=Decimal("1"),
            krw_amount_dec=Decimal("500000"),
            is_stale=False,
            is_fallback_fx=False,
        ),
    ]

    results, warnings = calculate_fund_navs(
        valuation_records=valuation_records,
        data_dir=tmp_path,
        as_of_date=as_of,
    )

    assert len(results) == 1
    assert results[0].asset_sum_krw_dec == Decimal("0")
    assert results[0].nav_krw_dec == Decimal("100000")
    assert len(warnings) >= 3