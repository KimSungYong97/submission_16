from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

from service.valuation.valuation import run_valuation


def _write_csv(path: Path, content: str) -> None:
    path.write_text(content.strip() + "\n", encoding="utf-8-sig")


def test_valuation_normal(tmp_path: Path) -> None:
    """정상: KRW/USD 보유 자산 평가 및 원화 환산"""
    _write_csv(
        tmp_path / "02_기초자산.csv",
        """
자산코드,자산명,자산유형,통화,상태
A01,국내채권,채권,KRW,정상
A02,해외주식,주식,USD,정상
""",
    )
    _write_csv(
        tmp_path / "04_평가이력.csv",
        """
평가기준일,자산코드,통화,평가금액
2026-09-30,A01,KRW,1000000
2026-09-30,A02,USD,10000
""",
    )
    _write_csv(
        tmp_path / "05_환율.csv",
        """
기준일,통화,매매기준율
2026-09-30,KRW,1
2026-09-30,USD,1350
""",
    )

    records, warnings = run_valuation(
        data_dir=tmp_path,
        as_of_date=date(2026, 9, 30),
    )

    by_code = {r.asset_code: r for r in records}
    assert set(by_code.keys()) == {"A01", "A02"}
    assert by_code["A01"].krw_amount_dec == Decimal("1000000")
    assert by_code["A01"].included_in_nav is True
    assert by_code["A01"].is_stale is False
    assert by_code["A01"].is_fallback_fx is False
    assert by_code["A02"].krw_amount_dec == Decimal("13500000")
    assert by_code["A02"].included_in_nav is True
    assert by_code["A02"].is_stale is False
    assert by_code["A02"].is_fallback_fx is False
    assert warnings == []


def test_valuation_boundary(tmp_path: Path) -> None:
    """경계: 기준일 초과 평가 미사용, 노후 평가(is_stale) 및 대체 환율(is_fallback_fx) 검증"""
    _write_csv(
        tmp_path / "02_기초자산.csv",
        """
자산코드,자산명,자산유형,통화,상태
B01,기준일초과테스트자산,채권,KRW,정상
B02,노후평가자산,채권,KRW,정상
B03,대체환율자산,주식,USD,정상
""",
    )
    _write_csv(
        tmp_path / "04_평가이력.csv",
        """
평가기준일,자산코드,통화,평가금액
2026-09-30,B01,KRW,1000000
2026-10-15,B01,KRW,9999999
2026-08-01,B02,KRW,2000000
2026-09-30,B03,USD,100
""",
    )
    _write_csv(
        tmp_path / "05_환율.csv",
        """
기준일,통화,매매기준율
2026-09-30,KRW,1
2026-09-28,USD,1300
""",
    )

    records, warnings = run_valuation(
        data_dir=tmp_path,
        as_of_date=date(2026, 9, 30),
        stale_days=10,
    )

    by_code = {r.asset_code: r for r in records}
    assert by_code["B01"].krw_amount_dec == Decimal("1000000")
    assert by_code["B01"].eval_date == date(2026, 9, 30)
    assert by_code["B01"].is_stale is False

    assert by_code["B02"].krw_amount_dec == Decimal("2000000")
    assert by_code["B02"].is_stale is True
    assert any("B02" in w for w in warnings)

    assert by_code["B03"].krw_amount_dec == Decimal("130000")
    assert by_code["B03"].is_fallback_fx is True
    assert any("B03" in w for w in warnings)


def test_valuation_exception(tmp_path: Path) -> None:
    """예외: 상환완료 자산 제외, 평가이력 누락 및 환율 누락 자산 제외·경고 기록"""
    _write_csv(
        tmp_path / "02_기초자산.csv",
        """
자산코드,자산명,자산유형,통화,상태
E01,만기상환채권,채권,KRW,상환완료
E02,평가누락자산,주식,KRW,정상
E03,환율누락달러자산,주식,USD,정상
""",
    )
    _write_csv(
        tmp_path / "04_평가이력.csv",
        """
평가기준일,자산코드,통화,평가금액
2026-09-30,E01,KRW,500000
2026-09-30,E03,USD,1000
""",
    )
    _write_csv(
        tmp_path / "05_환율.csv",
        """
기준일,통화,매매기준율
2026-09-30,KRW,1
""",
    )

    records, warnings = run_valuation(
        data_dir=tmp_path,
        as_of_date=date(2026, 9, 30),
    )

    by_code = {r.asset_code: r for r in records}
    assert by_code["E01"].included_in_nav is False
    assert not any("E01" in w for w in warnings)

    assert by_code["E02"].included_in_nav is False
    assert any("E02" in w for w in warnings)

    assert by_code["E03"].included_in_nav is False
    assert any("E03" in w for w in warnings)