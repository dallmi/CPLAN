"""Minimal .xlsx writer, the Python twin of `pipeline/studio/xlsx.js`.

The Week Ahead page writes its Excel file in the browser with `xlsx.js`. The
agent's sandbox has no browser, so the agent's Week Ahead tool writes the same
file with this module -- part for part, string for string, so the two produce
the same bytes. `tests/test_xlsx_writer.py` runs both on the same input and
compares the archives byte for byte: change one, change the other.

Standard library only. The module is bundled into a knowledge file and runs in
a sandbox where nothing can be installed.
"""

import calendar as _calendar
import datetime as _dt
import math as _math
import re
import struct as _struct
import zlib as _zlib

CONTENT_TYPES = r"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
</Types>"""

ROOT_RELS = r"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>"""

WORKBOOK_RELS = r"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""

STYLES = r"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<numFmts count="2"><numFmt numFmtId="164" formatCode="yyyy\-mm\-dd\ hh:mm"/><numFmt numFmtId="165" formatCode="yyyy\-mm\-dd"/></numFmts>
<fonts count="4"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="14"/><name val="Calibri"/></font><font><sz val="10"/><color rgb="FF5A5D5C"/><name val="Calibri"/></font></fonts>
<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FFECEBE4"/><bgColor indexed="64"/></patternFill></fill></fills>
<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" applyAlignment="1"><alignment vertical="top"/></xf></cellStyleXfs>
<cellXfs count="9">
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment vertical="top"/></xf>
<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1"><alignment vertical="bottom" wrapText="1"/></xf>
<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1" applyAlignment="1"><alignment vertical="top"/></xf>
<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment vertical="top"/></xf>
<xf numFmtId="165" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1" applyAlignment="1"><alignment vertical="top"/></xf>
<xf numFmtId="0" fontId="2" fillId="0" borderId="0" xfId="0" applyFont="1"/>
<xf numFmtId="0" fontId="3" fillId="0" borderId="0" xfId="0" applyFont="1"/>
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>
<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>
</cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>"""


def _esc(value):
    text = "" if value is None else _js_str(value)
    text = (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))
    # Control characters are illegal in XML 1.0 and Excel refuses the whole
    # file over one of them.
    return _CONTROL.sub("", text)


_CONTROL = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F]")


def _js_num(value):
    """A number as JavaScript's String() writes it, so the bytes agree."""
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e21:
        return str(int(value))
    text = repr(value)
    # Python writes 1e-07 where JavaScript writes 1e-7.
    return re.sub(r"e([+-])0*(\d)", lambda m: "e" + ("+" if m.group(1) == "+" else "-") + m.group(2), text)


def _js_str(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return _js_num(value)
    return str(value)


def column_name(index):
    name = ""
    n = index + 1
    while n > 0:
        rem = (n - 1) % 26
        name = chr(65 + rem) + name
        n = (n - 1) // 26
    return name


_DAY_PREFIX = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
_DATE_ONLY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _local(value):
    """The wall-clock datetime JavaScript's `new Date(value)` would read back.

    A string with a time and no zone is local time; a bare date or a string
    with a zone is an instant, shown in this machine's zone -- the rules of
    ECMAScript's date parser, which the browser's writer relies on.
    """
    if isinstance(value, _dt.datetime):
        return value
    if isinstance(value, _dt.date):
        return _dt.datetime(value.year, value.month, value.day)
    text = str(value)
    try:
        if _DATE_ONLY.match(text):
            instant = _dt.datetime.fromisoformat(text + "T00:00:00+00:00")
            return instant.astimezone().replace(tzinfo=None)
        parsed = _dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        return parsed.astimezone().replace(tzinfo=None)
    return parsed


def _date_serial(value):
    # Excel's day zero is 1899-12-30. Serials are written in the sheet's own
    # frame of reference: the local wall-clock time, never shifted by a zone.
    local = _local(value)
    if local is None:
        return None
    ms = _calendar.timegm((local.year, local.month, local.day,
                           local.hour, local.minute, local.second)) * 1000
    return (ms / 86400000) + 25569


def _day_serial(value):
    match = isinstance(value, str) and _DAY_PREFIX.match(value)
    if match:
        y, m, d = int(match.group(1)), int(match.group(2)), int(match.group(3))
    else:
        local = _local(value)
        if local is None:
            return None
        y, m, d = local.year, local.month, local.day
    try:
        ms = _calendar.timegm((y, m, d, 0, 0, 0)) * 1000
    except ValueError:
        return None
    return (ms - _calendar.timegm((1899, 12, 30, 0, 0, 0)) * 1000) / 86400000


def _workbook_xml(sheet_name, print_title_row):
    names = ""
    if print_title_row:
        quoted = sheet_name.replace("'", "''")
        ref = f"'{quoted}'!${print_title_row}:${print_title_row}"
        names = (f'<definedNames><definedName name="_xlnm.Print_Titles" localSheetId="0">'
                 f"{_esc(ref)}</definedName></definedNames>")
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">\n'
            f'<sheets><sheet name="{_esc(sheet_name)}" sheetId="1" r:id="rId1"/></sheets>{names}\n'
            "</workbook>")


def _cell_xml(ref, value, style):
    s = f' s="{style}"' if style else ""
    if value is None or value == "" and isinstance(value, str):
        return f'<c r="{ref}" s="{style}"/>' if style else ""
    if (isinstance(value, (int, float)) and not isinstance(value, bool)
            and _math.isfinite(value)):
        return f'<c r="{ref}"{s}><v>{_js_num(value)}</v></c>'
    return (f'<c r="{ref}"{s} t="inlineStr"><is><t xml:space="preserve">'
            f"{_esc(value)}</t></is></c>")


def _page_xml(options):
    footer = ""
    if options.get("footer"):
        text = "&L&8" + _js_str(options["footer"]).replace("&", "&&") + "&R&8Page &P of &N"
        footer = f"<headerFooter><oddFooter>{_esc(text)}</oddFooter></headerFooter>"
    orientation = "landscape" if options.get("landscape") else "portrait"
    fit = ' fitToWidth="1" fitToHeight="0"' if options.get("fitToWidth") else ""
    return ('<pageMargins left="0.3" right="0.3" top="0.4" bottom="0.5" header="0.2" footer="0.25"/>'
            f'<pageSetup paperSize="9" orientation="{orientation}"{fit}/>'
            + footer + "\n")


def build(*, columns=(), rows=(), sheet_name="Sheet1", title=None, print=None,  # noqa: A002
          collapsed=False):
    """The workbook as bytes. Same arguments as `xlsx.js`'s `build`.

    columns: [{header, width?, wrap?}]
    rows:    [{cells: [...], level?: 0|1, bold?: bool}]; a cell is a
             primitive, {"date": ...} or {"date": ..., "dateOnly": True}.
    title:   optional lines above the header.
    print:   optional {landscape, fitToWidth, footer}.
    """
    page = print
    sheet_name = (sheet_name or "Sheet1")[:31]
    columns = list(columns or [])
    rows = list(rows or [])
    title = list(title or [])
    grouped = any((row.get("level") or 0) > 0 for row in rows)
    header_row = len(title) + 2 if title else 1

    cols = ""
    if columns:
        cols = "<cols>" + "".join(
            f'<col min="{i + 1}" max="{i + 1}" width="{_js_num(c.get("width") or 18)}" customWidth="1"/>'
            for i, c in enumerate(columns)) + "</cols>"

    title_xml = ""
    if title:
        tall = ' ht="21" customHeight="1"'
        title_xml = "".join(
            f'<row r="{i + 1}"{tall if i == 0 else ""}>'
            f'{_cell_xml(f"A{i + 1}", line, 5 if i == 0 else 6)}</row>'
            for i, line in enumerate(title))
        title_xml += f'<row r="{len(title) + 1}" ht="6" customHeight="1"/>'

    header = (f'<row r="{header_row}" s="1" customFormat="1">'
              + "".join(_cell_xml(f"{column_name(i)}{header_row}", c.get("header"), 1)
                        for i, c in enumerate(columns))
              + "</row>")

    body = []
    for index, row in enumerate(rows):
        r = header_row + 1 + index
        level = row.get("level") or 0
        cells = []
        for i, value in enumerate(row.get("cells") or []):
            ref = f"{column_name(i)}{r}"
            wrap = i < len(columns) and columns[i].get("wrap")
            style = (8 if wrap else 3) if row.get("bold") else (7 if wrap else 0)
            if isinstance(value, dict) and "date" in value:
                if value.get("dateOnly"):
                    day = _day_serial(value["date"])
                    cells.append(_cell_xml(ref, "", style) if day is None else _cell_xml(ref, day, 4))
                else:
                    serial = _date_serial(value["date"])
                    cells.append(_cell_xml(ref, "", style) if serial is None else _cell_xml(ref, serial, 2))
            else:
                cells.append(_cell_xml(ref, value, style))
        # Child rows start hidden when collapsed, so the file opens on the
        # overview; expanding is one click on Excel's outline control.
        hidden = ' hidden="1"' if level > 0 and collapsed else ""
        outline = f' outlineLevel="{level}"' if level else ""
        body.append(f'<row r="{r}"{outline}{hidden}>{"".join(cells)}</row>')

    fit_to_page = bool(page and page.get("fitToWidth"))
    sheet_pr = ""
    if grouped or fit_to_page:
        sheet_pr = ("<sheetPr>"
                    + ('<outlinePr summaryBelow="0" summaryRight="0"/>' if grouped else "")
                    + ('<pageSetUpPr fitToPage="1"/>' if fit_to_page else "")
                    + "</sheetPr>")
    outline_state = ' outlineLevelRow="1"' if grouped and collapsed else ""
    last_col = column_name(max(0, len(columns) - 1))

    sheet = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">\n'
             f'{sheet_pr}<sheetViews><sheetView workbookViewId="0"><pane xSplit="1" '
             f'ySplit="{header_row}" topLeftCell="B{header_row + 1}" activePane="bottomRight" '
             'state="frozen"/></sheetView></sheetViews>\n'
             f'<sheetFormatPr defaultRowHeight="15"{outline_state}/>\n'
             f'{cols}<sheetData>{title_xml}{header}{"".join(body)}</sheetData>\n'
             f'<autoFilter ref="A{header_row}:{last_col}{header_row + len(rows)}"/>\n'
             f'{_page_xml(page) if page else ""}</worksheet>')

    return _zip([
        ("[Content_Types].xml", CONTENT_TYPES),
        ("_rels/.rels", ROOT_RELS),
        ("xl/workbook.xml", _workbook_xml(sheet_name, header_row if page else 0)),
        ("xl/_rels/workbook.xml.rels", WORKBOOK_RELS),
        ("xl/styles.xml", STYLES),
        ("xl/worksheets/sheet1.xml", sheet),
    ])


def _zip(files):
    # STORE (method 0) and a fixed date (1980-01-01), as the browser's writer
    # does: the same input always gives the same bytes.
    parts, central, offset = [], [], 0
    for name, text in files:
        name_bytes = name.encode("utf-8")
        data = text.encode("utf-8")
        crc = _zlib.crc32(data) & 0xFFFFFFFF
        local = _struct.pack("<IHHHHHIIIHH", 0x04034B50, 20, 0, 0, 0, 0x0021,
                             crc, len(data), len(data), len(name_bytes), 0)
        parts += [local, name_bytes, data]
        central.append(_struct.pack("<IHHHHHHIIIHHHHHII", 0x02014B50, 20, 20, 0, 0, 0,
                                    0x0021, crc, len(data), len(data), len(name_bytes),
                                    0, 0, 0, 0, 0, offset) + name_bytes)
        offset += len(local) + len(name_bytes) + len(data)
    size = sum(len(c) for c in central)
    end = _struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, len(files), len(files),
                       size, offset, 0)
    return b"".join(parts + central + [end])
