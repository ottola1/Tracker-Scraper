"""Google Sheet loading and dataframe filtering helpers."""

from collections.abc import Iterable, Mapping
from typing import Any
from urllib.parse import quote_plus

import pandas as pd


def fetch_sheet_data(sheet_id: str, sheet_name: str) -> pd.DataFrame:
    """Load a worksheet as a DataFrame using the CSV export endpoint."""
    encoded_sheet_name = quote_plus(sheet_name)
    url = f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv&sheet={encoded_sheet_name}"
    return pd.read_csv(url)


def resolve_column_name(dataframe: pd.DataFrame, selector: int | str, field_name: str) -> str:
    """Resolve a configured column selector (index or name) to an actual column name."""
    if isinstance(selector, int):
        if selector < 0:
            selector = len(dataframe.columns) + selector
        if selector < 0 or selector >= len(dataframe.columns):
            raise ValueError(
                f"Column index for '{field_name}' is out of range: {selector}. "
                f"Available columns: {len(dataframe.columns)}"
            )
        return dataframe.columns[selector]

    if isinstance(selector, str):
        selector = selector.strip()
        if selector in dataframe.columns:
            return selector

        if selector.lstrip("-").isdigit():
            return resolve_column_name(dataframe, int(selector), field_name)

    raise ValueError(
        f"Invalid column selector for '{field_name}': {selector}. "
        "Use a column name or column index in tracker_scraper/config.py."
    )


def get_column_mapping(
    dataframe: pd.DataFrame,
    column_selectors: Mapping[str, int | str],
) -> dict[str, str]:
    """Build a normalized mapping for required data fields to concrete columns."""
    try:
        return {
            field: resolve_column_name(dataframe, column_selectors[field], field)
            for field in ("era", "name", "portion", "quality", "links")
        }
    except (KeyError, ValueError) as exc:
        raise ValueError(
            "Unable to resolve the configured sheet columns. Check SHEET_NAME and COLUMN_SELECTORS in tracker_scraper/config.py."
        ) from exc


def normalize_era_selection(selection: Any) -> set[str] | None:
    """Normalize era filter input to a casefolded set, or None for no filter."""
    if selection is None:
        return None

    if isinstance(selection, str):
        items = [selection]
    else:
        try:
            items = list(selection)
        except TypeError:
            items = [selection]

    normalized = {str(item).strip().casefold() for item in items if str(item).strip()}
    return normalized or None


def format_era_selection(selection: Any) -> str:
    """Create a readable label for the current era selection."""
    if selection is None:
        return "all eras"

    if isinstance(selection, str):
        return selection.strip() or "all eras"

    try:
        items = [str(item).strip() for item in selection]
    except TypeError:
        return str(selection).strip() or "all eras"

    items = [item for item in items if item]
    return ", ".join(items) if items else "all eras"


def normalize_invalid_link_placeholders(placeholders: Iterable[Any]) -> set[str]:
    """Normalize placeholder values for robust case-insensitive matching."""
    return {str(item).strip().casefold() for item in placeholders if str(item).strip()}


def filter_rows(
    df: pd.DataFrame,
    columns: Mapping[str, str],
    allowed_portions: Iterable[str],
    allowed_qualities: Iterable[str],
) -> pd.DataFrame:
    """Apply null/quality/portion/link presence filtering to sheet rows."""
    era = df[columns["era"]]
    links = df[columns["links"]]
    portion = df[columns["portion"]]
    quality = df[columns["quality"]]
    keep = (
        portion.notna() & quality.notna()
        & portion.isin(allowed_portions) & quality.isin(allowed_qualities)
        & era.notna() & links.notna()
        & era.astype(str).str.strip().ne("") & links.astype(str).str.strip().ne("")
    )
    return df.loc[keep].reset_index(drop=True)


def load_filtered_rows(
    sheet_id: str,
    sheet_name: str,
    selectors: Mapping[str, int | str],
    portions: Iterable[str],
    qualities: Iterable[str],
    placeholders: Iterable[str],
    selected_eras: Any,
) -> tuple[pd.DataFrame, dict[str, str], dict[str, int]]:
    """Count placeholders before applying the optional era selection in both interfaces."""
    df = fetch_sheet_data(sheet_id, sheet_name)
    columns = get_column_mapping(df, selectors)
    rows = filter_rows(df, columns, portions, qualities)
    invalid = normalize_invalid_link_placeholders(placeholders)
    skip = rows[columns["links"]].astype(str).str.strip().str.casefold().isin(invalid)
    placeholder_count = int(skip.sum())
    eras = normalize_era_selection(selected_eras)
    if eras:
        skip |= ~rows[columns["era"]].astype(str).str.strip().str.casefold().isin(eras)
    if placeholder_count or eras:
        rows = rows.loc[~skip].reset_index(drop=True)
    stats = {
        "loaded_rows": len(df),
        "filtered_rows": len(rows),
        "placeholder_skipped": placeholder_count,
    }
    return rows, columns, stats
