from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pandas as pd


def parse_decimal(value: object) -> Decimal | None:
    """문자열/숫자 값을 float 오차 없이 Decimal로 변환"""
    if value is None or pd.isna(value):
        return None

    text = str(value).strip().replace(",", "")

    if text == "" or text.lower() in {"nan", "null", "none", "-"}:
        return None

    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def parse_date(value: object) -> date | None:
    """YYYY-MM-DD 형식 문자열을 date 객체로 변환"""
    if value is None or pd.isna(value):
        return None

    text = str(value).strip()

    if not text:
        return None

    normalized = text.replace("/", "-").replace(".", "-")
    try:
        return date.fromisoformat(normalized)
    except ValueError:
        return None


def _read_csv_df(csv_path: Path, date_cols: list[str] | None = None) -> pd.DataFrame:
    """모든 컬럼을 문자열로 읽어 공백을 정리하고 지정된 날짜 컬럼을 파싱"""
    df = pd.read_csv(Path(csv_path), dtype=str, keep_default_na=False, encoding="utf-8-sig")
    df.columns = [col.strip() for col in df.columns]

    for col in df.columns:
        df[col] = df[col].astype(str).str.strip()
    df = df[df.apply(lambda r: any(val != "" for val in r), axis=1)].reset_index(drop=True)

    if date_cols:
        for col in date_cols:
            if col in df.columns:
                df[col] = df[col].apply(parse_date)

    return df


def latest_by_date(
    df: pd.DataFrame,
    group_cols: str | list[str],
    date_col: str,
    as_of_date: date,
) -> pd.DataFrame:
    """기준일(당일 포함) 이하 행만 남긴 뒤 그룹별 가장 최근 일자 1건씩 반환"""
    if df.empty:
        return df.copy()

    group_list = [group_cols] if isinstance(group_cols, str) else list(group_cols)
    filtered = df[df[date_col].notna() & (df[date_col] <= as_of_date)].copy()

    if filtered.empty:
        return filtered

    filtered["_orig_order"] = filtered.index
    sorted_df = filtered.sort_values(by=[date_col, "_orig_order"], ascending=[True, True])
    latest_df = sorted_df.groupby(group_list, as_index=False).last()

    return latest_df.drop(columns=["_orig_order"]).reset_index(drop=True)


def load_funds(csv_path: Path = Path("data/01_펀드.csv")) -> pd.DataFrame:
    """01_펀드.csv를 DataFrame으로 로드"""
    df = _read_csv_df(Path(csv_path), date_cols=["설정일"])

    if "펀드코드" in df.columns:
        df["펀드코드"] = df["펀드코드"].str.upper()

    return df


def load_assets(csv_path: Path = Path("data/02_기초자산.csv")) -> pd.DataFrame:
    """02_기초자산.csv를 DataFrame으로 로드"""
    df = _read_csv_df(Path(csv_path), date_cols=["만기일"])

    if "자산코드" in df.columns:
        df["자산코드"] = df["자산코드"].str.upper()

    if "통화" in df.columns:
        df["통화"] = df["통화"].str.upper()

    return df


def load_holdings(csv_path: Path = Path("data/03_보유내역.csv")) -> pd.DataFrame:
    """03_보유내역.csv를 DataFrame으로 로드하고 지분율을 Decimal로 변환"""
    df = _read_csv_df(Path(csv_path), date_cols=["취득일"])

    if "펀드코드" in df.columns:
        df["펀드코드"] = df["펀드코드"].str.upper()

    if "자산코드" in df.columns:
        df["자산코드"] = df["자산코드"].str.upper()

    if "지분율" in df.columns:
        df["지분율_dec"] = df["지분율"].apply(parse_decimal)

    return df


def load_valuations(csv_path: Path = Path("data/04_평가이력.csv")) -> pd.DataFrame:
    """04_평가이력.csv를 DataFrame으로 로드하고 평가금액을 Decimal로 변환"""
    df = _read_csv_df(Path(csv_path), date_cols=["평가기준일"])

    if "자산코드" in df.columns:
        df["자산코드"] = df["자산코드"].str.upper()

    if "평가금액" in df.columns:
        df["평가금액_dec"] = df["평가금액"].apply(parse_decimal)

    return df


def load_fx_rates(csv_path: Path = Path("data/05_환율.csv")) -> pd.DataFrame:
    """05_환율.csv를 DataFrame으로 로드하고 매매기준율을 Decimal로 변환"""
    df = _read_csv_df(Path(csv_path), date_cols=["기준일"])

    if "통화" in df.columns:
        df["통화"] = df["통화"].str.upper()

    if "매매기준율" in df.columns:
        df["매매기준율_dec"] = df["매매기준율"].apply(parse_decimal)

    return df


def load_cash_debts(csv_path: Path = Path("data/06_펀드현금부채.csv")) -> pd.DataFrame:
    """06_펀드현금부채.csv를 DataFrame으로 로드하고 현금·부채를 Decimal로 변환"""
    df = _read_csv_df(Path(csv_path), date_cols=["기준일"])

    if "펀드코드" in df.columns:
        df["펀드코드"] = df["펀드코드"].str.upper()

    for col in ("현금", "부채"):
        if col in df.columns:
            df[f"{col}_dec"] = df[col].apply(parse_decimal)

    return df


def load_limits(csv_path: Path = Path("data/07_한도기준.csv")) -> pd.DataFrame:
    """07_한도기준.csv를 DataFrame으로 로드하고 한도비율을 Decimal로 변환"""
    df = _read_csv_df(Path(csv_path))

    if "펀드코드" in df.columns:
        df["펀드코드"] = df["펀드코드"].str.upper()

    if "한도구분" in df.columns:
        df["한도구분"] = df["한도구분"].str.upper()

    if "한도비율" in df.columns:
        df["한도비율_dec"] = df["한도비율"].apply(parse_decimal)

    return df


_LOADERS_BY_FILENAME = {
    "01_펀드.csv": load_funds,
    "02_기초자산.csv": load_assets,
    "03_보유내역.csv": load_holdings,
    "04_평가이력.csv": load_valuations,
    "05_환율.csv": load_fx_rates,
    "06_펀드현금부채.csv": load_cash_debts,
    "07_한도기준.csv": load_limits,
}


def load_from_data_dir(data_dir: Path, filename: str) -> pd.DataFrame:
    """입력 폴더(data_dir)와 파일명(filename)을 받아 해당 CSV를 로드"""
    loader = _LOADERS_BY_FILENAME.get(filename)
    target_path = Path(data_dir) / filename
    if loader is None:
        return _read_csv_df(target_path)
    return loader(target_path)


def load_dataset_from_dir(data_dir: Path) -> dict[str, pd.DataFrame]:
    """입력 폴더(data_dir)를 받아 01~07 CSV 전체를 딕셔너리로 로드"""
    base_dir = Path(data_dir)
    return {filename: loader(base_dir / filename) for filename, loader in _LOADERS_BY_FILENAME.items()}