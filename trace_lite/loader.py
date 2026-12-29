"""Загрузка и проверка CSV с транзакциями.

Задача модуля: принять любой файл и никогда не уронить приложение.
Возвращает очищенную таблицу, список предупреждений и список ошибок.
"""
from __future__ import annotations

import io
from dataclasses import dataclass, field

import pandas as pd

REQUIRED_COLUMNS = [
    "transaction_id",
    "timestamp",
    "sender_account",
    "receiver_account",
    "amount",
    "channel",
    "city",
    "sender_account_age_days",
]

# Необязательная колонка с разметкой (для бонуса «метрики качества»)
LABEL_ALIASES = ["is_suspicious", "label", "is_fraud", "suspicious", "fraud"]

# Частые варианты названий колонок -> каноническое имя
COLUMN_ALIASES = {
    "id": "transaction_id",
    "tx_id": "transaction_id",
    "transactionid": "transaction_id",
    "datetime": "timestamp",
    "date": "timestamp",
    "time": "timestamp",
    "sender": "sender_account",
    "from_account": "sender_account",
    "receiver": "receiver_account",
    "to_account": "receiver_account",
    "sum": "amount",
    "account_age_days": "sender_account_age_days",
    "sender_age_days": "sender_account_age_days",
}


@dataclass
class LoadResult:
    df: pd.DataFrame | None
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    has_labels: bool = False

    @property
    def ok(self) -> bool:
        return self.df is not None and not self.errors


def _read_raw(data: bytes) -> pd.DataFrame:
    """Читает CSV, перебирая кодировки и разделители."""
    last_err: Exception | None = None
    for enc in ("utf-8-sig", "utf-8", "cp1251"):
        try:
            text = data.decode(enc)
        except UnicodeDecodeError as e:
            last_err = e
            continue
        first_line = text.splitlines()[0] if text.strip() else ""
        sep = ";" if first_line.count(";") > first_line.count(",") else ","
        return pd.read_csv(io.StringIO(text), sep=sep, dtype=str, keep_default_na=False)
    raise ValueError(f"Не удалось прочитать файл как текст: {last_err}")


def _to_number(s: pd.Series) -> pd.Series:
    cleaned = (
        s.astype(str)
        .str.replace("\u00a0", "", regex=False)
        .str.replace(" ", "", regex=False)
        .str.replace("₸", "", regex=False)
        .str.replace(",", ".", regex=False)
    )
    return pd.to_numeric(cleaned, errors="coerce")


def load_transactions(source) -> LoadResult:
    """source: путь к файлу, bytes или file-like (например, UploadedFile из Streamlit)."""
    try:
        if isinstance(source, (bytes, bytearray)):
            data = bytes(source)
        elif hasattr(source, "read"):
            data = source.read()
            if isinstance(data, str):
                data = data.encode("utf-8")
        else:
            with open(source, "rb") as f:
                data = f.read()
    except Exception as e:  # noqa: BLE001
        return LoadResult(None, errors=[f"Файл не открывается: {e}"])

    if not data or not data.strip():
        return LoadResult(None, errors=["Файл пустой."])

    try:
        raw = _read_raw(data)
    except Exception as e:  # noqa: BLE001
        return LoadResult(None, errors=[f"Это не похоже на CSV: {e}"])

    # Нормализуем названия колонок
    rename = {}
    for c in raw.columns:
        key = str(c).strip().lower().replace(" ", "_")
        rename[c] = COLUMN_ALIASES.get(key, key)
    raw = raw.rename(columns=rename)

    missing = [c for c in REQUIRED_COLUMNS if c not in raw.columns]
    if missing:
        return LoadResult(
            None,
            errors=[
                "Не хватает колонок: " + ", ".join(missing),
                "Нужны колонки: " + ", ".join(REQUIRED_COLUMNS),
            ],
        )

    warnings: list[str] = []
    df = raw.copy()
    n0 = len(df)
    if n0 == 0:
        return LoadResult(None, errors=["В файле есть заголовок, но нет ни одной строки."])

    for c in ["transaction_id", "sender_account", "receiver_account", "channel", "city"]:
        df[c] = df[c].astype(str).str.strip()

    df["timestamp"] = pd.to_datetime(df["timestamp"].str.strip(), errors="coerce")
    df["amount"] = _to_number(df["amount"])
    df["sender_account_age_days"] = _to_number(df["sender_account_age_days"])
    df["channel"] = df["channel"].str.lower()

    bad = (
        df["timestamp"].isna()
        | df["amount"].isna()
        | (df["amount"] <= 0)
        | (df["transaction_id"] == "")
        | (df["sender_account"] == "")
        | (df["receiver_account"] == "")
    )
    if bad.any():
        warnings.append(
            f"Пропущено строк с ошибками: {int(bad.sum())} из {n0} "
            "(неверная дата, пустой счёт или сумма ≤ 0)."
        )
        df = df[~bad]

    age_bad = df["sender_account_age_days"].isna()
    if age_bad.any():
        warnings.append(
            f"У {int(age_bad.sum())} строк нет возраста счёта — признак возраста для них не используется."
        )

    dup = df["transaction_id"].duplicated(keep="first")
    if dup.any():
        warnings.append(f"Повторяющиеся transaction_id: {int(dup.sum())} — оставлена первая запись.")
        df = df[~dup]

    if len(df) == 0:
        return LoadResult(None, errors=["После проверки не осталось ни одной корректной строки."], warnings=warnings)

    # Разметка (необязательно)
    has_labels = False
    for alias in LABEL_ALIASES:
        if alias in df.columns:
            lab = df[alias].astype(str).str.strip().str.lower()
            df["label"] = lab.isin(["1", "true", "yes", "да", "suspicious", "fraud"]).astype(int)
            has_labels = True
            break

    keep = REQUIRED_COLUMNS + (["label"] if has_labels else [])
    df = df[keep].sort_values(["timestamp", "transaction_id"]).reset_index(drop=True)
    return LoadResult(df, errors=[], warnings=warnings, has_labels=has_labels)
