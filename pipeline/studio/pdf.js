/* A small PDF writer: draws laid-out HTML as a vector PDF, page by page.
 *
 * It does not lay anything out itself. The browser lays the page out with
 * its own CSS; this writer reads where every word, border and background
 * ended up and draws exactly that -- text as real, searchable text in the
 * standard Helvetica fonts (no font is embedded), borders and fills as
 * rectangles. Change the HTML and the PDF follows, with no second layout to
 * keep in step.
 *
 * What it draws: text (any size, regular or bold, any colour, uppercase via
 * text-transform, letter-spacing, clipped text with an ellipsis), solid
 * borders and solid background colours. What it does not draw: images, SVG,
 * canvas, ::before/::after content, rounded corners, shadows, gradients,
 * opacity. A page meant for this writer must keep to the first list; the
 * Week Ahead tests fail when the one-pager uses anything from the second.
 *
 * Each word is placed where the browser put it and stretched to the width
 * the browser gave it, so a page set in another font still lines up.
 *
 *   var blob = CplanPdf.fromElements([pageEl, ...],
 *     {width: 297, height: 210, left: 12, top: 10, title: "..."});   // mm
 */
(function () {
  "use strict";

  // Advance widths (1/1000 em) of Helvetica and Helvetica-Bold for the
  // WinAnsi codes 32-255, from Adobe's Core 14 font metrics.
  var WIDTHS = {
    regular: [278,278,355,556,556,889,667,191,333,333,389,584,278,333,278,278,556,556,556,556,556,556,556,556,556,556,278,278,584,584,584,556,1015,667,667,722,722,667,611,778,722,278,500,667,556,833,722,778,667,778,722,667,611,722,667,944,667,667,611,278,278,278,469,556,333,556,556,500,556,556,278,556,556,222,222,500,222,833,556,556,556,556,333,500,278,556,500,722,500,500,500,334,260,334,584,0,556,0,222,556,333,1000,556,556,333,1000,667,333,1000,0,611,0,0,222,222,333,333,350,556,1000,333,1000,500,333,944,0,500,667,278,333,556,556,556,556,260,556,333,737,370,556,584,333,737,333,400,584,333,333,333,556,537,278,333,333,365,556,834,834,834,611,667,667,667,667,667,667,1000,722,667,667,667,667,278,278,278,278,722,722,778,778,778,778,778,584,778,722,722,722,722,667,667,611,556,556,556,556,556,556,889,500,556,556,556,556,278,278,278,278,556,556,556,556,556,556,556,584,611,556,556,556,556,500,556,500],
    bold: [278,333,474,556,556,889,722,238,333,333,389,584,278,333,278,278,556,556,556,556,556,556,556,556,556,556,333,333,584,584,584,611,975,722,722,722,722,667,611,778,722,278,556,722,611,833,722,778,667,778,722,667,611,722,667,944,667,667,611,333,278,333,584,556,333,556,611,556,611,556,333,611,611,278,278,556,278,889,611,611,611,611,389,556,333,611,556,778,556,556,500,389,280,389,584,0,556,0,278,556,500,1000,556,556,333,1000,667,333,1000,0,611,0,0,278,278,500,500,350,556,1000,333,1000,556,333,944,0,500,667,278,333,556,556,556,556,280,556,333,737,370,556,584,333,737,333,400,584,333,333,333,611,556,278,333,333,365,556,834,834,834,611,722,722,722,722,722,722,1000,722,667,667,667,667,278,278,278,278,722,722,778,778,778,778,778,584,778,722,722,722,722,667,667,611,556,556,556,556,556,556,889,556,556,556,556,556,278,278,278,278,611,611,611,611,611,611,611,584,611,611,611,611,611,556,611,556]
  };
  // The WinAnsi codes 128-159 that are not Latin-1.
  var SPECIAL = {
    0x20AC: 128, 0x201A: 130, 0x0192: 131, 0x201E: 132, 0x2026: 133, 0x2020: 134, 0x2021: 135,
    0x02C6: 136, 0x2030: 137, 0x0160: 138, 0x2039: 139, 0x0152: 140, 0x017D: 142, 0x2018: 145,
    0x2019: 146, 0x201C: 147, 0x201D: 148, 0x2022: 149, 0x2013: 150, 0x2014: 151, 0x02DC: 152,
    0x2122: 153, 0x0161: 154, 0x203A: 155, 0x0153: 156, 0x017E: 158, 0x0178: 159
  };
  var PT = 72 / 25.4, PX = 0.75;      // points per mm, points per CSS pixel

  function winAnsi(ch) {
    var c = ch.charCodeAt(0);
    if (c >= 32 && c < 127) return c;
    if (c >= 160 && c <= 255) return c;
    if (c === 0x2212) return 45;        // minus sign
    if (c === 0x2009 || c === 0x202F) return 32;
    return SPECIAL[c] || 63;            // anything else prints as ?
  }
  function encode(text) {
    var out = [];
    for (var i = 0; i < text.length; i++) out.push(winAnsi(text[i]));
    return out;
  }
  function textWidth(codes, bold, size) {
    var w = bold ? WIDTHS.bold : WIDTHS.regular, sum = 0;
    codes.forEach(function (c) { sum += w[c - 32] || 0; });
    return sum / 1000 * size;
  }
  // A PDF string in plain ASCII: the rest as octal escapes.
  function pdfString(codes) {
    return "(" + codes.map(function (c) {
      if (c === 40 || c === 41 || c === 92) return "\\" + String.fromCharCode(c);
      if (c < 32 || c > 126) return "\\" + ("00" + c.toString(8)).slice(-3);
      return String.fromCharCode(c);
    }).join("") + ")";
  }
  function utf16(text) {
    var hex = "FEFF";
    for (var i = 0; i < text.length; i++) hex += ("000" + text.charCodeAt(i).toString(16).toUpperCase()).slice(-4);
    return "<" + hex + ">";
  }
  function n(x) { return (Math.round(x * 100) / 100).toString(); }

  function rgb(css) {
    var m = /rgba?\(([^)]+)\)/.exec(css || "");
    if (!m) return null;
    var p = m[1].split(/[\s,\/]+/).filter(Boolean).map(parseFloat);
    if (p.length > 3 && p[3] === 0) return null;
    return [p[0] / 255, p[1] / 255, p[2] / 255];
  }
  function colour(c, op) { return n(c[0]) + " " + n(c[1]) + " " + n(c[2]) + " " + op; }

  // --- One page: boxes first, words on top ------------------------------------
  function drawPage(root, geo) {
    var ops = [], origin = root.getBoundingClientRect();
    var X = function (px) { return geo.left + (px - origin.left) * PX; };
    var Y = function (px) { return geo.height - geo.top - (px - origin.top) * PX; };
    var fill = function (c, x, y, w, h) {
      if (w <= 0 || h <= 0) return;
      ops.push(colour(c, "rg") + " " + n(X(x)) + " " + n(Y(y + h)) + " " + n(w * PX) + " " + n(h * PX) + " re f");
    };

    var els = [root].concat(Array.prototype.slice.call(root.querySelectorAll("*")));
    els.forEach(function (el) {
      if (!el.getClientRects().length) return;
      var cs = getComputedStyle(el);
      if (cs.visibility === "hidden") return;
      var r = el.getBoundingClientRect(), bg = rgb(cs.backgroundColor);
      if (bg) fill(bg, r.left, r.top, r.width, r.height);
      ["Top", "Bottom", "Left", "Right"].forEach(function (side) {
        var w = parseFloat(cs["border" + side + "Width"]) || 0, c = rgb(cs["border" + side + "Color"]);
        if (!w || !c || cs["border" + side + "Style"] === "none") return;
        if (side === "Top") fill(c, r.left, r.top, r.width, w);
        if (side === "Bottom") fill(c, r.left, r.bottom - w, r.width, w);
        if (side === "Left") fill(c, r.left, r.top, w, r.height);
        if (side === "Right") fill(c, r.right - w, r.top, w, r.height);
      });
    });

    var cutLines = [];                  // clipping elements whose ellipsis is drawn
    var walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT), node, range = document.createRange();
    while ((node = walker.nextNode())) {
      var host = node.parentElement;
      if (!/\S/.test(node.data) || !host.getClientRects().length) continue;
      var cs = getComputedStyle(host);
      if (cs.visibility === "hidden") continue;
      var size = parseFloat(cs.fontSize) * PX, bold = parseInt(cs.fontWeight, 10) >= 600;
      var ink = rgb(cs.color) || [0, 0, 0], upper = cs.textTransform === "uppercase";
      var spacing = cs.letterSpacing === "normal" ? 0 : (parseFloat(cs.letterSpacing) || 0) * PX;
      // Where the text is cut off, and whether the cut shows an ellipsis.
      var clip = null, ellipsis = false, clipper = null;
      for (var a = host; a && a !== root.parentElement; a = a.parentElement) {
        var acs = getComputedStyle(a);
        if (acs.overflowX !== "visible") {
          var ar = a.getBoundingClientRect();
          clip = ar.right - (parseFloat(acs.borderRightWidth) || 0) - (parseFloat(acs.paddingRight) || 0);
          ellipsis = acs.textOverflow === "ellipsis";
          clipper = a;
          break;
        }
      }
      // One ellipsis per cut line, however many pieces of text the line holds:
      // what follows the cut is not shown.
      if (ellipsis && cutLines.indexOf(clipper) >= 0) continue;
      var words = [], m, re = /\S+/g;
      while ((m = re.exec(node.data))) {
        lines(m.index, m[0]).forEach(function (w) { if (w.box.width) words.push(w); });
      }
      var over = clip !== null && (words.some(function (w) { return w.box.right > clip + 0.5; }) ||
        (ellipsis && clipper.scrollWidth > clipper.clientWidth));
      // Cut text shows the characters that fit before the ellipsis, then the
      // ellipsis right after the last of them -- as the browser draws it.
      var dots = textWidth([133], bold, size) / PX, limit = over ? clip - (ellipsis ? dots : 0) : Infinity;
      for (var i = 0; i < words.length; i++) {
        var w = words[i], base = w.box.bottom - 0.212 * parseFloat(cs.fontSize);
        if (w.box.right <= limit + 0.5) { put(w.box.left, base, w.box.width, w.text); continue; }
        if (!ellipsis) continue;
        var k = w.text.length, end = w.box.left;
        while (k > 0) {
          range.setStart(node, w.at); range.setEnd(node, w.at + k);
          if (range.getBoundingClientRect().right <= limit + 0.5) { end = range.getBoundingClientRect().right; break; }
          k--;
        }
        if (k) put(w.box.left, base, end - w.box.left, w.text.slice(0, k));
        put(Math.min(end, limit), base, dots, "…");
        cutLines.push(clipper);
        break;
      }
    }
    // A word the browser broke over two lines -- "Keller-" and "Meier" after
    // the hyphen -- as one piece per line. Measured whole, its box spans both
    // lines, and the word would be drawn once, stretched across the column.
    function lines(at, text) {
      var rect = function (from, to) {
        range.setStart(node, from); range.setEnd(node, to);
        return range.getBoundingClientRect();
      };
      var whole = rect(at, at + text.length), first = rect(at, at + 1);
      if (whole.height < first.height * 1.5) return [{at: at, text: text, box: whole}];
      var out = [], from = 0, top = first.top;
      for (var i = 1; i <= text.length; i++) {
        var next = i < text.length ? rect(at + i, at + i + 1) : null;
        if (next && next.top < top + first.height / 2) continue;
        out.push({at: at + from, text: text.slice(from, i), box: rect(at + from, at + i)});
        if (next) { from = i; top = next.top; }
      }
      return out;
    }
    // One word where the browser put it, stretched to the width it was given.
    function put(x, base, width, text) {
      var codes = encode(upper ? text.toUpperCase() : text), natural = textWidth(codes, bold, size) + spacing * codes.length;
      var stretch = natural ? Math.max(50, Math.min(200, width * PX / natural * 100)) : 100;
      ops.push("BT /" + (bold ? "F2 " : "F1 ") + n(size) + " Tf " + colour(ink, "rg") + " " +
        n(spacing) + " Tc " + n(stretch) + " Tz 1 0 0 1 " + n(X(x)) + " " + n(Y(base)) +
        " Tm " + pdfString(codes) + " Tj ET");
    }
    return ops.join("\n");
  }

  // --- The file ---------------------------------------------------------------
  function fromElements(pages, opts) {
    var geo = {width: opts.width * PT, height: opts.height * PT, left: opts.left * PT, top: opts.top * PT};
    var objects = [];                                     // index + 1 is the object number
    var add = function (body) { objects.push(body); return objects.length; };
    var catalog = add(""), tree = add(""), info = add("<< /Title " + utf16(opts.title || "") + " /Producer (CPLAN) >>");
    var regular = add("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>");
    var bold = add("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>");
    var kids = pages.map(function (el) {
      var content = drawPage(el, geo);
      var stream = add("<< /Length " + content.length + " >>\nstream\n" + content + "\nendstream");
      return add("<< /Type /Page /Parent " + tree + " 0 R /MediaBox [0 0 " + n(geo.width) + " " + n(geo.height) + "]" +
        " /Resources << /Font << /F1 " + regular + " 0 R /F2 " + bold + " 0 R >> >> /Contents " + stream + " 0 R >>");
    });
    objects[catalog - 1] = "<< /Type /Catalog /Pages " + tree + " 0 R >>";
    objects[tree - 1] = "<< /Type /Pages /Count " + kids.length + " /Kids [" +
      kids.map(function (k) { return k + " 0 R"; }).join(" ") + "] >>";
    var out = "%PDF-1.4\n", offsets = [];
    objects.forEach(function (body, i) { offsets.push(out.length); out += (i + 1) + " 0 obj\n" + body + "\nendobj\n"; });
    var xref = out.length;
    out += "xref\n0 " + (objects.length + 1) + "\n0000000000 65535 f \n" +
      offsets.map(function (o) { return ("000000000" + o).slice(-10) + " 00000 n \n"; }).join("") +
      "trailer\n<< /Size " + (objects.length + 1) + " /Root " + catalog + " 0 R /Info " + info + " 0 R >>\n" +
      "startxref\n" + xref + "\n%%EOF\n";
    return new Blob([out], {type: "application/pdf"});
  }

  window.CplanPdf = {fromElements: fromElements};
})();
