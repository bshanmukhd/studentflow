"""Read uploaded CSV / Excel files into string DataFrames."""

from __future__ import annotations

import csv
import io
from pathlib import Path

import pandas as pd


class ReadError(ValueError):
    """A file could not be read. The message is shown to the user as-is."""


def _decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ReadError("The file is not a text file in a known encoding (UTF-8 or Windows-1252).")


def _sniff_sep(sample: str) -> str:
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        counts = {d: sample.count(d) for d in ",;\t|"}
        return max(counts, key=counts.get)


def read_table(path: Path) -> pd.DataFrame:
    """Return the file's first table with every column as a string (empty -> NA)."""
    suffix = path.suffix.lower()
    if suffix in (".xlsx", ".xlsm", ".xls"):
        try:
            df = _with_header(pd.read_excel(path, dtype=str, sheet_name=0, header=None))
        except Exception as e:  # noqa: BLE001 - surface a readable message
            raise ReadError(f"Excel file could not be opened: {e}") from e
    elif suffix in (".csv", ".txt", ".tsv"):
        text = _decode(path.read_bytes())
        if not text.strip():
            raise ReadError("The file is empty.")
        sep = "\t" if suffix == ".tsv" else _sniff_sep(text[:65536])
        try:
            df = _with_header(pd.read_csv(io.StringIO(text), sep=sep, dtype=str, keep_default_na=False, header=None))
        except Exception as e:  # noqa: BLE001
            raise ReadError(f"The CSV could not be parsed (separator '{sep}'): {e}") from e
    else:
        raise ReadError(f"Unsupported file type '{suffix}'. Upload a .csv or .xlsx file.")

    df.columns = [str(c).strip() for c in df.columns]
    df = df.loc[:, [c for c in df.columns if c and not c.startswith("Unnamed:")]]
    if df.empty or len(df.columns) == 0:
        raise ReadError("The file has no data rows.")
    for c in df.columns:
        s = df[c].astype("string").str.strip()
        df[c] = s.mask(s == "")
    return df


def _with_header(raw: pd.DataFrame) -> pd.DataFrame:
    """Use the real header row as column names.

    Plain exports have it in row 1. SAP list exports ("Dynamic List Display", SE16 → Excel) start with a title and
    blank rows, pad every cell with spaces and may repeat a label ("Order" twice); repeats become "Order#2".
    """
    raw = raw.apply(lambda c: c.astype("string").str.strip()).replace("", pd.NA)
    raw = raw.dropna(how="all").dropna(axis=1, how="all")
    if raw.empty:
        return raw
    filled = raw.head(30).notna().sum(axis=1)
    widest = int(filled.max())
    # header: first row that is about as wide as the widest of the first rows (a title row is one cell)
    hdr = next(i for i, n in filled.items() if n >= max(2, 0.5 * widest) or widest < 2)
    names, seen = [], {}
    for j, v in enumerate(raw.loc[hdr]):
        name = str(v) if pd.notna(v) else f"Unnamed: {j}"
        seen[name] = seen.get(name, 0) + 1
        names.append(name if seen[name] == 1 else f"{name}#{seen[name]}")
    body = raw.loc[raw.index > hdr]
    body.columns = names
    return body.reset_index(drop=True)


def parse_timestamps(s: pd.Series) -> tuple[pd.Series, str]:
    """Parse a string column into timestamps. Returns (parsed, description of the format used)."""
    s = s.astype("string")
    non_null = s.dropna()
    if non_null.empty:
        return pd.to_datetime(s, errors="coerce"), "none"
    sample = non_null.head(200)
    # German style 22.10.2023 or 22/10/2023 -> day first
    dayfirst = bool(sample.str.match(r"^\d{1,2}[./]\d{1,2}[./]\d{2,4}").mean() > 0.5)
    if dayfirst:
        parsed = pd.to_datetime(s, errors="coerce", dayfirst=True, format="mixed")
        return parsed, "day-first (DD.MM.YYYY)"
    try:
        parsed = pd.to_datetime(s, errors="coerce", format="ISO8601")
        if parsed.notna().sum() >= 0.9 * len(non_null):
            return _naive(parsed), "ISO (YYYY-MM-DD HH:MM:SS)"
    except (ValueError, TypeError):
        pass
    parsed = pd.to_datetime(s, errors="coerce", format="mixed")
    return _naive(parsed), "mixed"


def _naive(s: pd.Series) -> pd.Series:
    if getattr(s.dt, "tz", None) is not None:
        return s.dt.tz_convert("Europe/Berlin").dt.tz_localize(None)
    return s
