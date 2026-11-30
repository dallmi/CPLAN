(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  root.CplanXlsx = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  // Minimal .xlsx writer, no dependencies.
  //
  // Also inlined, byte for byte, into the coming-up page for its Excel export
  // (pipeline/report/coming_up_render.py). An edit here therefore changes that
  // page's golden file: regenerate it with
  //   python pipeline/scripts/report_dashboard.py --board coming-up --update-golden
  //
  // Has a Python twin, pipeline/report/xlsx_writer.py, which the agent's Week
  // Ahead tool writes the same workbook with. tests/test_xlsx_writer.py holds
  // the two to the same bytes: change one, change the other.
  //
  // Why not CSV: the studio's exports are read in Excel, and CSV loses
  // everything Excel is being used for -- column widths, a frozen header, real
  // dates that sort, and above all outline groups. The pack export is a parent
  // row with its activities beneath it, and "expand and collapse the pack" is
  // an .xlsx feature (outlineLevel) that no CSV can carry. A generated CSV also
  // hands Excel a locale guessing game over separators and date order.
  //
  // Why not a library: the studio ships as three static files served from disk,
  // with no bundler and no CDN reachable from the corp network. An .xlsx is a
  // ZIP of a handful of XML parts, and writing exactly the parts we need is
  // less code than vendoring a general-purpose library would be.

  const CRC_TABLE = (() => {
    const table = new Uint32Array(256);
    for (let i = 0; i < 256; i += 1) {
      let c = i;
      for (let k = 0; k < 8; k += 1) c = (c & 1) ? (0xEDB88320 ^ (c >>> 1)) : (c >>> 1);
      table[i] = c >>> 0;
    }
    return table;
  })();

  function crc32(bytes) {
    let c = 0xFFFFFFFF;
    for (let i = 0; i < bytes.length; i += 1) c = CRC_TABLE[(c ^ bytes[i]) & 0xFF] ^ (c >>> 8);
    return (c ^ 0xFFFFFFFF) >>> 0;
  }

  const encoder = new TextEncoder();

  // ZIP is written with STORE (method 0). Deflate would need CompressionStream,
  // which is async and not everywhere; an export of a few thousand rows is a
  // handful of megabytes uncompressed, which a local download handles fine.
  // Correctness over bytes: a valid archive every browser opens.
  function zip(files) {
    const parts = [];
    const central = [];
    let offset = 0;

    files.forEach(file => {
      const nameBytes = encoder.encode(file.name);
      const data = file.data;
      const sum = crc32(data);

      const local = new Uint8Array(30 + nameBytes.length);
      const lv = new DataView(local.buffer);
      lv.setUint32(0, 0x04034b50, true);   // local file header
      lv.setUint16(4, 20, true);           // version needed
      lv.setUint16(6, 0, true);            // flags
      lv.setUint16(8, 0, true);            // method: store
      lv.setUint16(10, 0, true);           // time
      lv.setUint16(12, 0x0021, true);      // date: 1980-01-01, fixed so the
                                           // same input always produces the
                                           // same bytes
      lv.setUint32(14, sum, true);
      lv.setUint32(18, data.length, true);
      lv.setUint32(22, data.length, true);
      lv.setUint16(26, nameBytes.length, true);
      lv.setUint16(28, 0, true);
      local.set(nameBytes, 30);

      parts.push(local, data);

      const dir = new Uint8Array(46 + nameBytes.length);
      const dv = new DataView(dir.buffer);
      dv.setUint32(0, 0x02014b50, true);   // central directory header
      dv.setUint16(4, 20, true);
      dv.setUint16(6, 20, true);
      dv.setUint16(8, 0, true);
      dv.setUint16(10, 0, true);
      dv.setUint16(12, 0, true);
      dv.setUint16(14, 0x0021, true);
      dv.setUint32(16, sum, true);
      dv.setUint32(20, data.length, true);
      dv.setUint32(24, data.length, true);
      dv.setUint16(28, nameBytes.length, true);
      dv.setUint32(42, offset, true);
      dir.set(nameBytes, 46);
      central.push(dir);

      offset += local.length + data.length;
    });

    const centralSize = central.reduce((n, c) => n + c.length, 0);
    const end = new Uint8Array(22);
    const ev = new DataView(end.buffer);
    ev.setUint32(0, 0x06054b50, true);     // end of central directory
    ev.setUint16(8, files.length, true);
    ev.setUint16(10, files.length, true);
    ev.setUint32(12, centralSize, true);
    ev.setUint32(16, offset, true);

    return new Blob([...parts, ...central, end],
      {type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'});
  }

  function esc(value) {
    return String(value === null || value === undefined ? '' : value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      // Control characters are illegal in XML 1.0 and Excel refuses the whole
      // file over one of them. Source data has carried stray ones before.
      .replace(/[\x00-\x08\x0B\x0C\x0E-\x1F]/g, '');
  }

  function columnName(index) {
    let name = '';
    let n = index + 1;
    while (n > 0) {
      const rem = (n - 1) % 26;
      name = String.fromCharCode(65 + rem) + name;
      n = Math.floor((n - 1) / 26);
    }
    return name;
  }

  // Excel's day zero is 1899-12-30 (the 1900 leap-year bug is baked into the
  // format). Serials are written in the sheet's own frame of reference, so the
  // date is read back as the local wall-clock time the studio displays -- not
  // shifted by the reader's timezone.
  function dateSerial(value) {
    const date = value instanceof Date ? value : new Date(value);
    if (Number.isNaN(date.getTime())) return null;
    const local = Date.UTC(date.getFullYear(), date.getMonth(), date.getDate(),
      date.getHours(), date.getMinutes(), date.getSeconds());
    return (local / 86400000) + 25569;
  }
  // A calendar day as a whole serial. "2026-11-30" is that day wherever the
  // file is opened: parsing it with Date would read UTC midnight, which is an
  // hour into the day in Zurich and leaves a fraction Excel shows as 01:00.
  function daySerial(value) {
    let y, m, d;
    const match = typeof value === 'string' && /^(\d{4})-(\d{2})-(\d{2})/.exec(value);
    if (match) {
      y = +match[1]; m = +match[2] - 1; d = +match[3];
    } else {
      const date = value instanceof Date ? value : new Date(value);
      if (Number.isNaN(date.getTime())) return null;
      y = date.getFullYear(); m = date.getMonth(); d = date.getDate();
    }
    return (Date.UTC(y, m, d) - Date.UTC(1899, 11, 30)) / 86400000;
  }


  const CONTENT_TYPES = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
</Types>`;

  const ROOT_RELS = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>`;

  const WORKBOOK_RELS = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>`;

  // Nine cell styles, in this order: 0 plain, 1 header (bold on a fill,
  // wrapping so a narrow column's header can take two lines), 2 date/time,
  // 3 bold (the pack summary rows), 4 date only (opt-in per cell with
  // {date, dateOnly: true}; the coming-up export's day column), 5 title (the
  // first line of options.title), 6 note (its further lines, grey), 7 plain
  // wrapping and 8 bold wrapping (body cells of a column with wrap: true).
  //
  // Body cells are top-aligned: once one cell in a row wraps onto a second
  // line, a bottom-aligned neighbour would sit a line lower than the text it
  // belongs to. The base style carries the alignment as well: a cell written
  // without s= falls back to it in LibreOffice, not to cellXfs 0, and sat at
  // the bottom of the row while its styled neighbours sat at the top.
  const STYLES = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<numFmts count="2"><numFmt numFmtId="164" formatCode="yyyy\\-mm\\-dd\\ hh:mm"/><numFmt numFmtId="165" formatCode="yyyy\\-mm\\-dd"/></numFmts>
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
</styleSheet>`;

  // printTitleRow: the header row Excel repeats at the top of every printed
  // page. A sheet name inside a reference is quoted, its own quotes doubled.
  function workbookXml(sheetName, printTitleRow) {
    const names = printTitleRow
      ? `<definedNames><definedName name="_xlnm.Print_Titles" localSheetId="0">${
          esc(`'${sheetName.replace(/'/g, "''")}'!$${printTitleRow}:$${printTitleRow}`)}</definedName></definedNames>`
      : '';
    return `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
<sheets><sheet name="${esc(sheetName)}" sheetId="1" r:id="rId1"/></sheets>${names}
</workbook>`;
  }

  function cellXml(ref, value, style) {
    if (value === null || value === undefined || value === '') {
      return style ? `<c r="${ref}" s="${style}"/>` : '';
    }
    if (typeof value === 'number' && Number.isFinite(value)) {
      return `<c r="${ref}"${style ? ` s="${style}"` : ''}><v>${value}</v></c>`;
    }
    return `<c r="${ref}"${style ? ` s="${style}"` : ''} t="inlineStr"><is><t xml:space="preserve">${esc(value)}</t></is></c>`;
  }

  // Margins in inches, narrow: the sheets are wide, and every millimetre at
  // the sides is type size once the page is scaled to one page width. In the
  // footer "&" starts a code (&P page, &N pages, &8 font size), so a literal
  // ampersand in the text is doubled.
  function pageXml(print) {
    const footer = print.footer
      ? `<headerFooter><oddFooter>${esc(`&L&8${String(print.footer).replace(/&/g, '&&')}&R&8Page &P of &N`)}</oddFooter></headerFooter>`
      : '';
    return '<pageMargins left="0.3" right="0.3" top="0.4" bottom="0.5" header="0.2" footer="0.25"/>'
      + `<pageSetup paperSize="9" orientation="${print.landscape ? 'landscape' : 'portrait'}"${
          print.fitToWidth ? ' fitToWidth="1" fitToHeight="0"' : ''}/>`
      + footer + '\n';
  }

  /**
   * columns: [{header, width, wrap?: boolean}]
   * rows:    [{cells: [...], level?: 0|1, bold?: boolean, collapsedChildren?: boolean}]
   *          A cell may be a primitive, or {date: <Date|string>} for a real
   *          date cell.
   * title:   optional lines above the header -- the first large and bold, the
   *          rest as grey notes -- then a thin spacer row. They say what the
   *          file is and what it was filtered on, which nothing else in a
   *          forwarded workbook does. The header, its frozen pane and the
   *          filter row move down beneath them.
   * print:   optional {landscape, fitToWidth, footer}: A4, every column on one
   *          page width, the header repeated on each page, and a footer with
   *          the given text on the left and "Page n of m" on the right.
   */
  function build(options) {
    const sheetName = (options.sheetName || 'Sheet1').slice(0, 31);
    const columns = options.columns || [];
    const rows = options.rows || [];
    const grouped = rows.some(row => (row.level || 0) > 0);
    const title = options.title || [];
    const print = options.print || null;
    // Title lines, then one spacer row, then the header.
    const headerRow = title.length ? title.length + 2 : 1;

    const cols = columns.length
      ? `<cols>${columns.map((c, i) =>
          `<col min="${i + 1}" max="${i + 1}" width="${c.width || 18}" customWidth="1"/>`).join('')}</cols>`
      : '';

    const titleXml = title.length
      ? title.map((line, i) => `<row r="${i + 1}"${i === 0 ? ' ht="21" customHeight="1"' : ''}>${
          cellXml(`A${i + 1}`, line, i === 0 ? 5 : 6)}</row>`).join('')
        + `<row r="${title.length + 1}" ht="6" customHeight="1"/>`
      : '';

    const header = `<row r="${headerRow}" s="1" customFormat="1">${
      columns.map((c, i) => cellXml(`${columnName(i)}${headerRow}`, c.header, 1)).join('')}</row>`;

    const body = rows.map((row, index) => {
      const r = headerRow + 1 + index;
      const level = row.level || 0;
      const cells = (row.cells || []).map((value, i) => {
        const ref = `${columnName(i)}${r}`;
        const wrap = columns[i] && columns[i].wrap;
        const style = row.bold ? (wrap ? 8 : 3) : (wrap ? 7 : 0);
        if (value && typeof value === 'object' && 'date' in value) {
          if (value.dateOnly) {
            const day = daySerial(value.date);
            return day === null ? cellXml(ref, '', style) : cellXml(ref, day, 4);
          }
          const serial = dateSerial(value.date);
          return serial === null ? cellXml(ref, '', style) : cellXml(ref, serial, 2);
        }
        return cellXml(ref, value, style);
      }).join('');
      // Child rows start hidden so the file opens showing one line per pack --
      // the overview the export exists for. Expanding is one click on the
      // outline control Excel draws in the margin.
      const hidden = level > 0 && options.collapsed ? ' hidden="1"' : '';
      return `<row r="${r}"${level ? ` outlineLevel="${level}"` : ''}${hidden}>${cells}</row>`;
    }).join('');

    // summaryBelow="0" puts the parent row ABOVE its children, which is how a
    // pack and its activities read. Excel's default is the other way round and
    // would attach every pack's control to the row beneath its last activity.
    const fitToPage = print && print.fitToWidth;
    const sheetPr = grouped || fitToPage
      ? `<sheetPr>${grouped ? '<outlinePr summaryBelow="0" summaryRight="0"/>' : ''}${
          fitToPage ? '<pageSetUpPr fitToPage="1"/>' : ''}</sheetPr>`
      : '';
    const outlineState = grouped && options.collapsed
      ? ' outlineLevelRow="1"'
      : '';

    // The header row AND the first column are frozen. These sheets are fifteen
    // columns wide; with only the header pinned, scrolling right to reach the
    // pillars or the pack ID loses the activity name, and every row becomes a
    // line of values belonging to nothing.
    const sheet = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
${sheetPr}<sheetViews><sheetView workbookViewId="0"><pane xSplit="1" ySplit="${headerRow}" topLeftCell="B${headerRow + 1}" activePane="bottomRight" state="frozen"/></sheetView></sheetViews>
<sheetFormatPr defaultRowHeight="15"${outlineState}/>
${cols}<sheetData>${titleXml}${header}${body}</sheetData>
<autoFilter ref="A${headerRow}:${columnName(Math.max(0, columns.length - 1))}${headerRow + rows.length}"/>
${print ? pageXml(print) : ''}</worksheet>`;

    return zip([
      {name: '[Content_Types].xml', data: encoder.encode(CONTENT_TYPES)},
      {name: '_rels/.rels', data: encoder.encode(ROOT_RELS)},
      {name: 'xl/workbook.xml', data: encoder.encode(workbookXml(sheetName, print ? headerRow : 0))},
      {name: 'xl/_rels/workbook.xml.rels', data: encoder.encode(WORKBOOK_RELS)},
      {name: 'xl/styles.xml', data: encoder.encode(STYLES)},
      {name: 'xl/worksheets/sheet1.xml', data: encoder.encode(sheet)}
    ]);
  }

  return {build, columnName, dateSerial, daySerial, crc32};
});
