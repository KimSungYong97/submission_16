from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

import pandas as pd

from service.limit.limit_audit import warn_invalid_limit_rate
from service.nav.nav import FundAssetAttribution
from service.nav.nav_balance import to_decimal_or_none

_OPERATORS: tuple[str, ...] = ("!=", ">=", "<=", "==", "=", ">", "<")


@dataclass(frozen=True)
class LimitRuleSpec:
    """07_한도기준.csv 한 행에서 파싱한 한도 규칙 명세"""

    fund_code: str
    limit_code: str
    limit_name: str
    target_code: str
    limit_pct_dec: Decimal
    group_by: str
    filters: tuple[tuple[str, str, str], ...]


def _parse_date_or_none(val: Any) -> date | None:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    s = str(val).strip()
    if not s or s.lower() in {"nan", "nat", "none", "-"}:
        return None
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        parsed = pd.to_datetime(s, errors="coerce")
        if pd.isna(parsed):
            return None
        return parsed.date()


def build_asset_meta_map(
    assets_df: pd.DataFrame,
    as_of_date: date | None = None,
) -> dict[str, dict[str, Any]]:
    """02_기초자산.csv에서 자산코드별 메타 속성 맵을 생성합니다."""
    meta_by_asset: dict[str, dict[str, Any]] = {}
    if assets_df.empty or "자산코드" not in assets_df.columns:
        return meta_by_asset

    ref_date = as_of_date or date.today()

    for _, row in assets_df.iterrows():
        code = str(row.get("자산코드", "")).strip().upper()
        if not code:
            continue

        group_code = str(
            row.get("차주그룹코드", row.get("차주그룹", ""))
        ).strip().upper()
        asset_type = str(row.get("자산유형", "")).strip()
        currency = str(row.get("통화", "")).strip().upper()

        maturity_date = _parse_date_or_none(
            row.get("만기일", row.get("만기일자", row.get("만기")))
        )
        rem_days_raw = to_decimal_or_none(
            row.get("잔존만기일수", row.get("잔존만기_일"))
        )
        if rem_days_raw is not None:
            remaining_days: int | None = int(rem_days_raw)
        elif maturity_date is not None:
            remaining_days = (maturity_date - ref_date).days
        else:
            remaining_days = None

        extra_cols = {
            col: ("" if pd.isna(row.get(col)) else str(row.get(col)).strip())
            for col in assets_df.columns
        }

        meta_by_asset[code] = {
            "자산코드": code,
            "차주그룹코드": group_code,
            "자산유형": asset_type,
            "통화": currency,
            "만기일": maturity_date.isoformat() if maturity_date else "",
            "잔존만기일수": remaining_days,
            "raw": extra_cols,
        }

    return meta_by_asset


def _infer_default_group_by(limit_code: str, target_val: str) -> str:
    code = limit_code.strip().upper()
    if code == "L01":
        return "자산코드"
    if code == "L02":
        return "차주그룹코드"
    if code in {"L03", "L04"}:
        return "전체"
    if target_val in {"자산유형", "동일자산유형"}:
        return "자산유형"
    if target_val in {"통화", "외화"}:
        return "통화"
    return "전체"


def _infer_default_filters(
    limit_code: str,
    target_val: str,
    group_by: str,
) -> tuple[tuple[str, str, str], ...]:
    code = limit_code.strip().upper()
    if code == "L03" and target_val in {"", "ALL", "전체", "*", "부동산"}:
        return (("자산유형", "==", "부동산"),)
    if code == "L04" and target_val in {"", "ALL", "전체", "*", "외화자산", "외화"}:
        return (("통화", "!=", "KRW"), ("통화", "!=", ""))
    if group_by == "차주그룹코드" and target_val and target_val not in {
        "ALL",
        "전체",
        "*",
        "L02",
        "차주그룹코드",
        "동일차주그룹",
    }:
        return (("차주그룹코드", "==", target_val),)
    if (
        group_by == "자산유형"
        and target_val
        and target_val not in {"ALL", "전체", "*", "자산유형", "동일자산유형"}
    ):
        return (("자산유형", "==", target_val),)
    return ()


def parse_filters(filter_expr: str) -> tuple[tuple[str, str, str], ...]:
    """'자산유형=대출;잔존만기일수<=365' 형태의 필터 문자열을 파싱합니다."""
    if not filter_expr:
        return ()

    parsed: list[tuple[str, str, str]] = []
    for raw_cond in filter_expr.split(";"):
        cond = raw_cond.strip()
        if not cond:
            continue
        matched_op = next((op for op in _OPERATORS if op in cond), None)
        if not matched_op:
            continue
        left, right = cond.split(matched_op, 1)
        field = left.strip()
        op = "==" if matched_op == "=" else matched_op
        value = right.strip()
        if field:
            parsed.append((field, op, value))

    return tuple(parsed)


def _match_single_filter(
    attr: FundAssetAttribution,
    meta: dict[str, Any],
    field: str,
    op: str,
    expected: str,
) -> bool:
    actual_val: Any
    if field == "자산코드":
        actual_val = attr.asset_code
    elif field == "자산명":
        actual_val = attr.asset_name
    elif field in meta:
        actual_val = meta[field]
    else:
        actual_val = meta.get("raw", {}).get(field, "")

    if field == "잔존만기일수":
        if actual_val is None:
            return False
        lhs: Any = Decimal(str(actual_val))
        rhs: Any = to_decimal_or_none(expected)
        if rhs is None:
            return False
    else:
        lhs = str(actual_val).strip().upper()
        rhs = expected.strip().upper()

    if op == "==":
        return lhs == rhs
    if op == "!=":
        return lhs != rhs
    if op == ">=":
        return lhs >= rhs
    if op == "<=":
        return lhs <= rhs
    if op == ">":
        return lhs > rhs
    if op == "<":
        return lhs < rhs
    return False


def matches_filters(
    attr: FundAssetAttribution,
    meta: dict[str, Any],
    filters: tuple[tuple[str, str, str], ...],
) -> bool:
    """자산 귀속 건이 모든 필터 조건을 만족하는지 확인합니다."""
    return all(_match_single_filter(attr, meta, f, op, val) for f, op, val in filters)


def build_limit_rules(
    limits_df: pd.DataFrame,
    warnings: list[str],
) -> list[LimitRuleSpec]:
    """07_한도기준.csv에서 한도 규칙 목록을 동적으로 구성합니다."""
    if limits_df.empty:
        return []

    target_col = next(
        (
            c
            for c in ("대상코드", "한도대상", "자산코드", "차주그룹코드", "차주그룹")
            if c in limits_df.columns
        ),
        None,
    )
    name_col = next(
        (c for c in ("한도명", "한도구분명") if c in limits_df.columns),
        None,
    )
    group_col = next(
        (c for c in ("집계기준", "그룹기준", "집계축") if c in limits_df.columns),
        None,
    )
    filter_col = next(
        (c for c in ("필터조건", "조건식", "적용조건") if c in limits_df.columns),
        None,
    )

    rules: list[LimitRuleSpec] = []

    for _, row in limits_df.iterrows():
        fund_code = str(row.get("펀드코드", "")).strip().upper()
        limit_code = str(row.get("한도구분", "")).strip().upper()
        raw_rate = row.get("한도비율_dec", row.get("한도비율"))
        target_val = str(row.get(target_col, "")).strip().upper() if target_col else ""

        if not fund_code or not limit_code:
            continue

        rate_dec = to_decimal_or_none(raw_rate)
        if rate_dec is None:
            warn_invalid_limit_rate(warnings, fund_code, limit_code, target_val, raw_rate)
            continue

        raw_name = str(row.get(name_col, "")).strip() if name_col else ""
        limit_name = raw_name or limit_code

        raw_group = str(row.get(group_col, "")).strip() if group_col else ""
        group_by = raw_group or _infer_default_group_by(limit_code, target_val)

        raw_filter = str(row.get(filter_col, "")).strip() if filter_col else ""
        filters = parse_filters(raw_filter) or _infer_default_filters(
            limit_code, target_val, group_by
        )

        effective_target = target_val if target_val else limit_name

        rules.append(
            LimitRuleSpec(
                fund_code=fund_code,
                limit_code=limit_code,
                limit_name=limit_name,
                target_code=effective_target,
                limit_pct_dec=rate_dec,
                group_by=group_by,
                filters=filters,
            )
        )

    return rules