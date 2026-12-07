from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_DOWN

import pandas as pd

def to_krw_amount(
    amount_dec: Decimal,
    currency: str,
    fx_df: pd.DataFrame,
    as_of_date: date,
) -> tuple[Decimal | None, Decimal | None, str | None]:
    """
    통화별 환율을 적용해 (적용환율, 원화평가액, 경고메시지_또는_None)을 반환합니다.
    - KRW: 환율 1 적용
    - 기준일 환율 존재: 해당 환율 적용
    - 기준일 환율 부재 + 다른 날짜 환율 존재: 가장 가까운 날짜 환율 적용 + 경고 메시지 반환
    - 해당 통화 환율 정보 자체가 없음: (None, None, 경고메시지) 반환
    """
    curr = currency.strip().upper()
    if curr == "KRW":
        fx_rate_dec = Decimal("1")
        krw_amount_dec = (amount_dec * fx_rate_dec).quantize(
            Decimal("1"), rounding=ROUND_DOWN
        )
        return fx_rate_dec, krw_amount_dec, None

    if fx_df.empty or "통화" not in fx_df.columns or "기준일" not in fx_df.columns:
        return None, None, f"{as_of_date} {curr} 환율 정보 없음(환율 데이터 비어 있음)"

    curr_df = fx_df[
        (fx_df["통화"] == curr)
        & fx_df["기준일"].notna()
        & fx_df["매매기준율_dec"].notna()
    ].copy()

    if curr_df.empty:
        return None, None, f"{curr} 환율 정보가 아예 없어 원화 환산 생략"

    # 1. 기준일 당일 환율 우선 적용
    exact_df = curr_df[curr_df["기준일"] == as_of_date]
    if not exact_df.empty:
        rate_val = exact_df.iloc[0]["매매기준율_dec"]
        if not isinstance(rate_val, Decimal):
            return None, None, f"{as_of_date} {curr} 환율 값 파싱 실패"
        krw_amount_dec = (amount_dec * rate_val).quantize(
            Decimal("1"), rounding=ROUND_DOWN
        )
        return rate_val, krw_amount_dec, None

    # 2. 기준일 환율 미존재 시 날짜 차이가 가장 작은 환율 선택(동률이면 기준일 이전 우선)
    curr_df["_day_diff"] = curr_df["기준일"].apply(
        lambda d: abs((d - as_of_date).days)
    )
    curr_df["_is_after"] = curr_df["기준일"].apply(
        lambda d: 1 if d > as_of_date else 0
    )
    nearest_row = curr_df.sort_values(
        by=["_day_diff", "_is_after", "기준일"],
        ascending=[True, True, False],
    ).iloc[0]

    nearest_date = nearest_row["기준일"]
    rate_val = nearest_row["매매기준율_dec"]
    if not isinstance(rate_val, Decimal):
        return None, None, f"{curr} 대체 환율({nearest_date}) 값 파싱 실패"

    krw_amount_dec = (amount_dec * rate_val).quantize(
        Decimal("1"), rounding=ROUND_DOWN
    )
    warn_msg = (
        f"{as_of_date} {curr} 환율 없어 가장 가까운 일자({nearest_date}) 환율 적용"
    )
    return rate_val, krw_amount_dec, warn_msg