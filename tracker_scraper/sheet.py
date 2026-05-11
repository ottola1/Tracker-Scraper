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
        "Use a column name or column index in Tracker_Scraper.py."
    )


def get_column_mapping(
    dataframe: pd.DataFrame,
    column_selectors: Mapping[str, int | str],
) -> dict[str, str]:
    """Build a normalized mapping for required data fields to concrete columns."""
    try:
        return {
            "era": resolve_column_name(dataframe, column_selectors["era"], "era"),
            "name": resolve_column_name(dataframe, column_selectors["name"], "name"),
            "portion": resolve_column_name(dataframe, column_selectors["portion"], "portion"),
            "quality": resolve_column_name(dataframe, column_selectors["quality"], "quality"),
            "links": resolve_column_name(dataframe, column_selectors["links"], "links"),
        }
    except ValueError as exc:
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
    era_col = columns["era"]
    portion_col = columns["portion"]
    quality_col = columns["quality"]
    links_col = columns["links"]

    df = df.dropna(subset=[era_col, links_col, portion_col, quality_col])

    filtered = df[
        df[portion_col].isin(allowed_portions)
        & df[quality_col].isin(allowed_qualities)
    ]

    filtered = filtered[
        (filtered[era_col].astype(str).str.strip() != "")
        & (filtered[links_col].astype(str).str.strip() != "")
    ].reset_index(drop=True)

    return filtered
