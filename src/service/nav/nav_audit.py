from __future__ import annotations

from datetime import date
from decimal import Decimal

from service.valuation.valuation import ValuationRecord


def warn_empty_holdings(warnings: list[str]) -> None:
    """펀드 보유 지분율 데이터가 비어 있을 때 경고를 남깁니다."""
    warnings.append("[정합성] 펀드 보유 지분율 데이터가 비어 있습니다.")


def warn_future_acquisition(
    warnings: list[str],
    fund_code: str,
    asset_code: str,
    acquisition_date: date,
    as_of_date: date,
) -> None:
    """보유내역의 취득일이 기준일 이후인 경우 NAV 귀속에서 제외했음을 경고합니다."""
    warnings.append(
        f"[기준일/제외] {fund_code} / {asset_code}: "
        f"취득일({acquisition_date})이 기준일({as_of_date})보다 늦음 -> 귀속액 제외"
    )


def warn_future_fund_inception(
    warnings: list[str],
    fund_code: str,
    fund_name: str,
    inception_date: date,
    as_of_date: date,
) -> None:
    """펀드 설정일이 기준일 이후인 경우 기준일 시점 미설정으로 간주해 제외했음을 경고합니다."""
    warnings.append(
        f"[기준일/제외] {fund_code} ({fund_name}): "
        f"설정일({inception_date})이 기준일({as_of_date})보다 늦음 -> NAV 산출 제외"
    )


def warn_invalid_share(
    warnings: list[str],
    fund_code: str,
    asset_code: str,
    share_pct_dec: Decimal | None,
) -> None:
    """지분율이 누락/형식 오류이거나 음수일 때 귀속액 계산에서 제외했음을 경고합니다."""
    if share_pct_dec is None:
        warnings.append(
            f"[누락/정합성] {fund_code} / {asset_code}: 지분율 누락 또는 형식 오류 -> 귀속액 제외"
        )
    elif share_pct_dec < Decimal("0"):
        warnings.append(
            f"[정합성] {fund_code} / {asset_code}: 음수 지분율({share_pct_dec}%) 감지 -> 귀속액 제외"
        )


def warn_missing_valuation_asset(
    warnings: list[str],
    fund_code: str,
    asset_code: str,
) -> None:
    """지분율 테이블에 있으나 F-01 기초자산 평가 결과에 없는 자산코드일 때 경고를 남깁니다."""
    warnings.append(
        f"[정합성] {fund_code} / {asset_code}: 기초자산 평가 결과에 없는 코드 -> 귀속액 제외"
    )


def warn_redeemed_in_holdings(
    warnings: list[str],
    fund_code: str,
    rec: ValuationRecord,
    share_pct_dec: Decimal,
) -> None:
    """상환완료 자산이 지분율 테이블에 남아 있을 때 불일치 경고를 남기고 NAV 제외 사유를 기록합니다."""
    warnings.append(
        f"[정합성/제외] {fund_code} / {rec.asset_code} ({rec.asset_name}): "
        f"상환완료 자산이 지분율에 포함(지분율 {share_pct_dec}%) -> 규칙에 따라 NAV 제외"
    )


def warn_unvalued_asset(
    warnings: list[str],
    fund_code: str,
    rec: ValuationRecord,
) -> None:
    """원화평가액이 미산출된 자산이 있어 펀드귀속액을 계산할 수 없을 때 사유와 함께 경고합니다."""
    warnings.append(
        f"[미산출/경고] {fund_code} / {rec.asset_code} ({rec.asset_name}): "
        f"원화평가액 미산출로 펀드귀속액 계산 불가 (사유: {rec.note})"
    )


def warn_special_valuation_applied(
    warnings: list[str],
    fund_code: str,
    rec: ValuationRecord,
) -> None:
    """오래된 평가나 대체 환율이 적용된 자산이 펀드귀속액에 반영될 때 판단 기록용 경고를 남깁니다."""
    if rec.is_stale or rec.is_fallback_fx:
        warnings.append(
            f"[평가유의/반영] {fund_code} / {rec.asset_code} ({rec.asset_name}): "
            f"특이 평가 반영됨 -> {rec.note}"
        )


def warn_share_sum_mismatch(
    warnings: list[str],
    share_sum_by_asset: dict[str, Decimal],
    records_by_code: dict[str, ValuationRecord],
) -> None:
    """동일 기초자산의 펀드별 지분율 합계가 100%가 아닐 때 불일치 자산을 경고합니다."""
    for asset_code, total_share in sorted(share_sum_by_asset.items()):
        if total_share != Decimal("100"):
            asset_name = records_by_code[asset_code].asset_name
            warnings.append(
                f"[정합성] {asset_code} ({asset_name}): "
                f"펀드별 지분율 합계가 {total_share}% (100%와 불일치)"
            )


def warn_maturity_mismatch(
    warnings: list[str],
    fund_code: str,
    asset_code: str,
    asset_name: str,
    status: str,
    maturity_date: date | None,
    eval_date: date | None,
    as_of_date: date,
) -> None:
    """
    기초자산의 만기일과 상태 또는 평가기준일이 맞지 않을 때 경고를 남깁니다.
- 만기일이 기준일 이하인데 상태가 '상환완료'가 아닌 경우
- 평가기준일이 만기일을 초과하는 경우
    """
    if not isinstance(maturity_date, date):
        return

    if maturity_date <= as_of_date and status != "상환완료":
        warnings.append(
            f"[정합성/만기] {fund_code} / {asset_code} ({asset_name}): "
            f"만기일({maturity_date})이 기준일({as_of_date}) 이하인데 상태가 '{status}'임"
        )

    if isinstance(eval_date, date) and eval_date > maturity_date:
        warnings.append(
            f"[정합성/만기] {fund_code} / {asset_code} ({asset_name}): "
            f"평가기준일({eval_date})이 만기일({maturity_date})보다 늦음"
        )