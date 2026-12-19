"""Read the list of companies from an .xlsx, .csv or .json file."""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from .config import REQUIRED_COLUMNS
from .models import InputRow, InputWorkbook


class InputError(ValueError):
    pass


def normalize_domain(value: Any) -> str:
    text = str(value or "").strip().lower()
    if not text:
        return ""
    text = re.sub(r"^[a-z][a-z0-9+.-]*://", "", text)
    text = text.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    text = text.split("@", 1)[-1]
    text = text.split(":", 1)[0]
    text = text.strip().strip(".")
    text = text.removeprefix("www.")
    return text


def _stringify_header(value: Any) -> str:
    return str(value).strip().lstrip("\ufeff") if value is not None else ""


# Common spreadsheet labels are normalized before matching. Case, spaces, and
# punctuation (for example "Company Name" vs "company_name") are ignored.
HEADER_ALIASES: dict[str, set[str]] = {
    "company_name": {
        "company",
        "organization",
        "organisation",
        "startup",
        "startup_name",
        "company_title",
    },
    "website": {
        "website_url",
        "official_website",
        "official_site",
        "company_website",
        "web_address",
        "website_link",
    },
    "domain": {"domain_name", "company_domain", "website_domain", "root_domain"},
    "team_size": {
        "company_size",
        "employee_count",
        "employee_range",
        "employees",
        "employees_range",
        "headcount",
        "team_count",
    },
    "niche": {"industry", "sector", "category", "industries"},
    "wellfound_profile_url": {
        "wellfound_url",
        "wellfound_profile",
        "profile_url",
        "wellfound_company_url",
    },
    "date_scraped": {"scraped_date", "scraped_at", "date_collected", "discovery_date"},
    "wellfound_company_id": {"wellfound_id", "company_id", "wellfound_company_slug"},
}


def _normalize_header(value: Any) -> str:
    text = _stringify_header(value).casefold()
    return re.sub(r"[^a-z0-9]+", "_", text).strip("_")


def canonical_header(value: Any) -> str:
    normalized = _normalize_header(value)
    for canonical, aliases in HEADER_ALIASES.items():
        if normalized == canonical or normalized in aliases:
            return canonical
    return normalized


def _missing_core_columns(canonical_headers: list[str]) -> list[str]:
    """Return the minimum columns needed to process a row.

    The legacy layout has an explicit domain and niche column, while the
    verified Wellfound export has only an official website. The latter is
    enough because the domain is derived from the URL.
    """
    present = set(canonical_headers)
    missing: list[str] = []
    if "company_name" not in present:
        missing.append("company_name (or Startup Name)")
    if "website" not in present and "domain" not in present:
        missing.append("website (or domain)")
    return missing


def _wellfound_slug(value: Any) -> str:
    text = str(value or "").strip()
    match = re.search(r"/company/([^/?#]+)", text, flags=re.IGNORECASE)
    if match:
        return match.group(1).strip()
    if text and "://" not in text and "/" not in text:
        return text
    return ""


def _build_input_row(
    headers: list[str],
    canonical_headers: list[str],
    values: list[Any],
    row_number: int,
) -> InputRow:
    data: dict[str, Any] = {}
    for index, key in enumerate(canonical_headers):
        if key:
            data.setdefault(key, values[index])

    # Verified exports use "Employee Range"; "Exact Member Count" is a useful
    # fallback when the range is blank.
    if not str(data.get("team_size") or "").strip():
        exact = data.get("exact_member_count")
        if str(exact or "").strip():
            data["team_size"] = exact

    profile_url = data.get("wellfound_profile_url")
    if not str(data.get("wellfound_company_id") or "").strip():
        slug = _wellfound_slug(profile_url)
        if slug:
            data["wellfound_company_id"] = slug

    domain = normalize_domain(data.get("domain")) or normalize_domain(data.get("website"))
    return InputRow(
        row_number=row_number,
        values=values,
        data=data,
        domain=domain,
        company_name=str(data.get("company_name") or "").strip(),
        wellfound_company_id=str(data.get("wellfound_company_id") or "").strip(),
    )


def _find_header_row(ws) -> int:
    max_scan = min(ws.max_row or 1, 10)
    for row_idx in range(1, max_scan + 1):
        values = {
            canonical_header(ws.cell(row=row_idx, column=col).value)
            for col in range(1, min(ws.max_column or 1, 40) + 1)
        }
        if "company_name" in values and ("website" in values or "domain" in values):
            return row_idx
    return 1


def _header_cells(ws, row_idx: int) -> list[tuple[str, int]]:
    cells: list[tuple[str, int]] = []
    for col in range(1, (ws.max_column or 0) + 1):
        header = _stringify_header(ws.cell(row=row_idx, column=col).value)
        if header:
            cells.append((header, col))
    return cells


def _select_input_sheet(wb):
    """Pick the first sheet whose header row has all required columns.

    Fall back to the sheet with the most matching headers, then to the first
    sheet and the old heuristic. This handles workbooks with an instructions
    or cover sheet before the data.
    """
    required = {column.casefold() for column in REQUIRED_COLUMNS}
    best: tuple[int, Any, int, list[tuple[str, int]]] | None = None
    for ws in wb.worksheets:
        max_scan = min(ws.max_row or 1, 10)
        for row_idx in range(1, max_scan + 1):
            cells = _header_cells(ws, row_idx)
            if not cells:
                continue
            normalized = {canonical_header(header) for header, _ in cells}
            matches = len(required & normalized)
            if "company_name" in normalized and ("website" in normalized or "domain" in normalized):
                return ws, row_idx, cells
            if best is None or matches > best[0]:
                best = (matches, ws, row_idx, cells)
    if best is not None:
        return best[1], best[2], best[3]
    ws = wb.worksheets[0]
    row_idx = _find_header_row(ws)
    return ws, row_idx, _header_cells(ws, row_idx)


def _read_xlsx(path: Path) -> InputWorkbook:
    wb = load_workbook(path, data_only=False)
    if not wb.sheetnames:
        raise InputError("Workbook has no sheets")
    ws, header_row, header_cells = _select_input_sheet(wb)
    headers = [header for header, _ in header_cells]
    column_indexes = [col for _, col in header_cells]
    canonical_headers = [canonical_header(header) for header in headers]
    if not headers:
        raise InputError("Could not find a header row")

    missing = _missing_core_columns(canonical_headers)
    if missing:
        raise InputError("Missing required columns: " + ", ".join(missing))

    number_formats: dict[str, str] = {}
    for idx, header in enumerate(headers):
        actual_col = column_indexes[idx]
        for row_idx in range(header_row + 1, min(header_row + 5, ws.max_row or header_row) + 1):
            cell = ws.cell(row=row_idx, column=actual_col)
            if cell.value not in (None, ""):
                number_formats[header] = cell.number_format or "General"
                break
        number_formats.setdefault(header, "General")

    widths: dict[str, float] = {}
    for idx, header in enumerate(headers):
        actual_col = column_indexes[idx]
        width = ws.column_dimensions[get_column_letter(actual_col)].width
        if width:
            widths[header] = width

    rows: list[InputRow] = []
    for row_idx in range(header_row + 1, (ws.max_row or 0) + 1):
        values = [ws.cell(row=row_idx, column=col).value for col in column_indexes]
        if all(v in (None, "") for v in values):
            continue
        rows.append(_build_input_row(headers, canonical_headers, values, row_idx))
    if not rows:
        raise InputError("The spreadsheet has no data rows")
    wb.close()
    return InputWorkbook(
        path=path,
        sheet_name=ws.title,
        headers=headers,
        rows=rows,
        number_formats=number_formats,
        column_widths=widths,
    )


def _read_csv(path: Path) -> InputWorkbook:
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        sample = fh.read(4096)
        fh.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        reader = csv.reader(fh, dialect)
        all_rows = [row for row in reader if any(str(cell).strip() for cell in row)]
    if not all_rows:
        raise InputError("CSV is empty")
    headers = [_stringify_header(cell) for cell in all_rows[0]]
    while headers and headers[-1] == "":
        headers.pop()
    canonical_headers = [canonical_header(header) for header in headers]
    missing = _missing_core_columns(canonical_headers)
    if missing:
        raise InputError("Missing required columns: " + ", ".join(missing))
    rows: list[InputRow] = []
    for offset, raw in enumerate(all_rows[1:], start=2):
        values = [raw[i] if i < len(raw) else "" for i in range(len(headers))]
        rows.append(_build_input_row(headers, canonical_headers, values, offset))
    if not rows:
        raise InputError("The CSV has no data rows")
    return InputWorkbook(
        path=path,
        sheet_name=path.stem[:31] or "Companies",
        headers=headers,
        rows=rows,
        number_formats={header: "General" for header in headers},
        column_widths={},
    )


def _read_json(path: Path) -> InputWorkbook:
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise InputError(f"Could not read JSON: {exc}") from exc

    if isinstance(payload, dict):
        records = payload.get("records")
    else:
        records = payload
    if not isinstance(records, list):
        raise InputError("JSON must be a list of records or contain a 'records' list")
    records = [record for record in records if isinstance(record, dict)]
    if not records:
        raise InputError("The JSON file has no records")

    headers = [_stringify_header(key) for key in records[0]]
    headers = [header for header in headers if header]
    canonical_headers = [canonical_header(header) for header in headers]
    missing = _missing_core_columns(canonical_headers)
    if missing:
        raise InputError("Missing required columns: " + ", ".join(missing))

    rows: list[InputRow] = []
    for offset, record in enumerate(records, start=2):
        values = [record.get(header) for header in headers]
        if all(value in (None, "") for value in values):
            continue
        rows.append(_build_input_row(headers, canonical_headers, values, offset))
    if not rows:
        raise InputError("The JSON file has no data rows")
    return InputWorkbook(
        path=path,
        sheet_name="Verified",
        headers=headers,
        rows=rows,
        number_formats={header: "General" for header in headers},
        column_widths={},
    )


def read_input(path: Path) -> InputWorkbook:
    if not path.exists():
        raise InputError(f"File not found: {path}")
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return _read_csv(path)
    if suffix == ".json":
        return _read_json(path)
    if suffix in {".xlsx", ".xlsm"}:
        return _read_xlsx(path)
    if suffix == ".xls":
        raise InputError(
            "Old .xls files are not supported. Save the file as .xlsx, .csv or .json first."
        )
    raise InputError("Only .xlsx, .xlsm, .csv and .json files are supported")
