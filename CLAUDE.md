# CPLAN — working rules

## Week Ahead one-pager and its PDF

Stand: 03.12.2026.

The One-pager button saves a PDF straight to the downloads. The PDF has no
layout of its own: `pipeline/studio/pdf.js` draws the laid-out HTML sheet
(`#op-sheet` in `pipeline/dashboard/coming-up.template.html`) as a vector PDF.

- **Every change to the one-pager is made in the sheet** (the `op-` CSS classes,
  `buildOnePager`, `fitSheet`, `layoutFull`). Never draw one-pager content in
  `pdf.js` directly; it reaches the PDF by itself.
- **The writer draws text, solid borders and solid fills only.** If a change
  needs anything else — an image, SVG, `::before`/`::after` content, rounded
  corners, shadows, gradients, opacity, italics, underlines, dashed borders —
  teach `pdf.js` to draw it in the same change, then extend
  `test_the_sheet_uses_only_what_the_pdf_writer_draws` to allow it.
- After any one-pager change, regenerate the golden file, run
  `tests/test_coming_up_browser.py` (the word-for-word parity and page-count
  tests compare the downloaded PDF with the printed sheet), then press the
  button in a real browser and open the downloaded PDF to look at it.
- The print route (Alt-click, or any writer failure) shows the same sheet;
  keep both working.
