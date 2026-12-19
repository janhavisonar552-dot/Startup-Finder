"""Write a small, formatted .xlsx workbook with the standard library only."""

from __future__ import annotations

import json
import re
import zipfile
from typing import Any
from xml.sax.saxutils import escape

_NUMERIC_COLUMNS = {"employee_min", "employee_max", "completeness", "member_count_exact"}
#: Entities escaped inside XML attributes.
_XML_ATTR_ENTITIES = {'"': "&quot;"}


def cell_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _column_letter(index: int) -> str:
    """1-based column index -> A, B, ... AA."""
    result = ""
    while index > 0:
        index, remainder = divmod(index - 1, 26)
        result = chr(65 + remainder) + result
    return result


def _xml_text(value: Any) -> str:
    text = cell_text(value)
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
    return escape(text, {'"': "&quot;"})


def _cell_xml(ref: str, value: Any, *, style: int = 0, numeric: bool = False) -> str:
    if value is None or value == "":
        return f'<c r="{ref}" s="{style}"/>' if style else ""
    if numeric:
        try:
            number = int(value)
        except TypeError, ValueError:
            numeric = False
        else:
            return f'<c r="{ref}" s="{style}"><v>{number}</v></c>'
    # Inline strings are not formulas, so the original text is preserved
    # exactly (including a leading "=", "+", "-" or "@").
    text = cell_text(value)
    return (
        f'<c r="{ref}" s="{style}" t="inlineStr"><is>'
        f'<t xml:space="preserve">{_xml_text(text)}</t></is></c>'
    )


def xlsx_bytes(
    rows: list[dict[str, Any]],
    columns: tuple[str, ...],
    header_map: dict[str, str] | None = None,
    *,
    sheet_name: str = "Companies",
    widths: dict[str, float] | None = None,
    link_columns: tuple[str, ...] = (),
) -> bytes:
    """Build a valid OOXML workbook with inline strings.

    The sheet has a frozen header row, an auto-filter, readable column widths
    and clickable hyperlinks for the URL columns.
    """
    headers = list(columns)
    labels = [(header_map or {}).get(column, column) for column in headers]
    sheet_rows: list[str] = []
    header_cells = "".join(
        _cell_xml(f"{_column_letter(index)}1", label, style=1)
        for index, label in enumerate(labels, start=1)
    )
    sheet_rows.append(f'<row r="1">{header_cells}</row>')
    hyperlinks: list[tuple[str, str]] = []
    for row_index, row in enumerate(rows, start=2):
        cells = []
        for col_index, column in enumerate(headers, start=1):
            value = row.get(column, "")
            letter = _column_letter(col_index)
            ref = f"{letter}{row_index}"
            text = cell_text(value)
            is_link = column in link_columns and text.lower().startswith(("http://", "https://"))
            if is_link:
                hyperlinks.append((ref, text))
                cells.append(_cell_xml(ref, text, style=2))
                continue
            cells.append(
                _cell_xml(
                    ref,
                    value,
                    style=0,
                    numeric=column in _NUMERIC_COLUMNS,
                )
            )
        sheet_rows.append(f'<row r="{row_index}">{"".join(cells)}</row>')

    last_col = _column_letter(len(headers))
    last_row = max(1, len(rows) + 1)
    cols_xml = ""
    if widths:
        entries = []
        for index, column in enumerate(headers, start=1):
            width = widths.get(column)
            if not width:
                continue
            entries.append(
                f'<col min="{index}" max="{index}" width="{float(width):.1f}" customWidth="1"/>'
            )
        if entries:
            cols_xml = "<cols>" + "".join(entries) + "</cols>"
    links_xml = ""
    rels_xml = ""
    if hyperlinks:
        rels = []
        links = []
        for index, (ref, url) in enumerate(hyperlinks, start=1):
            rel_id = f"rId{index}"
            rels.append(
                f'<Relationship Id="{rel_id}" '
                'Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                'relationships/hyperlink" '
                f'Target="{escape(url, _XML_ATTR_ENTITIES)}" TargetMode="External"/>'
            )
            links.append(f'<hyperlink ref="{ref}" r:id="{rel_id}"/>')
        links_xml = "<hyperlinks>" + "".join(links) + "</hyperlinks>"
        rels_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
            'relationships">' + "".join(rels) + "</Relationships>"
        )
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<dimension ref="A1:{last_col}{last_row}"/>'
        '<sheetViews><sheetView workbookViewId="0">'
        '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
        "</sheetView></sheetViews>"
        '<sheetFormatPr defaultRowHeight="15"/>'
        f"{cols_xml}"
        f"<sheetData>{''.join(sheet_rows)}</sheetData>"
        f'<autoFilter ref="A1:{last_col}{last_row}"/>'
        f"{links_xml}"
        "</worksheet>"
    )

    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="3"><font><sz val="11"/><name val="Calibri"/></font>'
        '<font><b/><sz val="11"/><name val="Calibri"/></font>'
        '<font><u/><sz val="11"/><color rgb="FF0563C1"/><name val="Calibri"/></font>'
        "</fonts>"
        '<fills count="3"><fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FFEFF3F8"/>'
        '<bgColor indexed="64"/></patternFill></fill></fills>'
        '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="3">'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>'
        '<xf numFmtId="0" fontId="2" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
        "</cellXfs>"
        '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
        "</styleSheet>"
    )

    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/styles.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        "</Types>"
    )

    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/></Relationships>'
    )

    safe_sheet_name = re.sub(r"[\\/*?:\[\]]", "-", str(sheet_name))[:31] or "Sheet1"
    workbook = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets><sheet name="{escape(safe_sheet_name, _XML_ATTR_ENTITIES)}" '
        'sheetId="1" r:id="rId1"/></sheets></workbook>'
    )

    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        'Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
        'Target="styles.xml"/></Relationships>'
    )

    import io

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", root_rels)
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        archive.writestr("xl/styles.xml", styles_xml)
        archive.writestr("xl/worksheets/sheet1.xml", sheet_xml)
        if rels_xml:
            archive.writestr("xl/worksheets/_rels/sheet1.xml.rels", rels_xml)
    data = buffer.getvalue()
    # Fail fast if the archive is malformed.
    with zipfile.ZipFile(io.BytesIO(data)) as check:
        if check.testzip() is not None:
            raise RuntimeError("generated XLSX failed ZIP integrity check")
    return data
