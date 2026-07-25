# Alt Text Tool

Generates and injects alt text for images using Claude, across five formats:

| Format | How it works | Tested end-to-end? |
|---|---|---|
| **PDF** (tagged only) | Walks the structure tree, writes into the `/Alt` tag | ✅ |
| **Word (.docx)** | Writes into the image's `descr` attribute | ✅ |
| **PowerPoint (.pptx)** | Writes into the picture's `descr` attribute | ✅ |
| **Images (.jpg/.png)** | Generates text; embeds as IPTC/XMP metadata if `exiftool` is present | ✅ |
| **Google Docs (native)** | Separate tool — a Google Apps Script, not a Python script | ⚠️ built but not run — see note below |

Three ways to use the first four:
- **`streamlit_app.py`** — drag-and-drop web page for the whole team.
- **`alt_text_cli.py`** — command line, for anyone comfortable with a terminal.
- Both share the same logic, split across `pdf_alt_text_core.py`, `docx_alt_text.py`, `pptx_alt_text.py`, `image_alt_text.py`, and `claude_alt_text.py`.

Google Docs is separate: **`google_docs_alt_text.gs`**, explained further down.

---

## Setup

```bash
pip install -r requirements.txt
export ANTHROPIC_API_KEY=sk-ant-...
```

For image metadata embedding, also install `exiftool` (not required — without
it, alt text is still generated, just not written into the file):
```bash
# macOS
brew install exiftool
# Debian/Ubuntu
sudo apt-get install libimage-exiftool-perl
```
(`packages.txt` in this repo already tells Streamlit Community Cloud to
install it automatically if you deploy there.)

## Command line

```bash
python alt_text_cli.py input.pdf  -o output.pdf   --dry-run
python alt_text_cli.py input.docx -o output.docx
python alt_text_cli.py input.pptx -o output.pptx
python alt_text_cli.py input.jpg  -o output.jpg
```
`--force` overwrites existing alt text instead of just filling in what's missing.
Every run writes a `.report.json` alongside the output — skim it before sending anything out.

## Web app (for the whole team)

```bash
streamlit run streamlit_app.py
```
Same file uploader handles all four formats — it detects the extension and
routes automatically. See the earlier setup notes in this repo (or ask) for
deploying to Streamlit Community Cloud with a password gate and stored API key.

---

## PDF — the one with a catch

A PDF is only accessible if it's **tagged** — it has an internal structure
tree marking headings, paragraphs, and figures. This tool fills in alt text
on tags that already exist; it can't invent tag structure for an untagged
PDF. Fix that at the source instead:
- **Word**: enable "Document structure tags for accessibility" on export, or run Check Accessibility first.
- **Google Docs**: tags automatically on export — no setting to find.
- **InDesign**: check "Create Tagged PDF" on export.

## Word / PowerPoint — the "already has alt text" heuristic

Both formats sometimes auto-fill a placeholder into the alt text field —
PowerPoint defaults it to the image's filename ("img4.png"), which isn't a
real description. The tool treats filename-like or generic ("Picture 1")
existing text as *not* real alt text, and generates a description anyway.
Genuine existing descriptions are left alone unless you pass `--force` /
check "Overwrite existing alt text."

## Images — why metadata, and what it actually does

There's no universal "alt text slot" for a bare image file the way there is
for a document. The closest real standard is IPTC's `AltTextAccessibility`
field in XMP metadata — Photoshop and a growing number of CMSs (WordPress
6.8+, some DAM systems) read it and auto-populate alt text on upload. That's
what gets written when `exiftool` is available. Either way, the generated
text also shows up in the report for pasting manually wherever it needs to go.

## Google Docs — why this one's different, and what to know before using it

Google's public REST API (the kind a Python script calls) has **no way to
set image alt text at all** — that capability only exists in **Google Apps
Script**, which runs inside your own Google account rather than as a
standalone script you execute locally. So `google_docs_alt_text.gs` is a
different technology (JavaScript, installed inside the Doc itself via
Extensions > Apps Script) — full setup steps are in the comments at the top
of that file.

One honest caveat: I built this one against Google's documented, stable
`DocumentApp` APIs, but couldn't run it end-to-end the way I tested
everything else here (it needs a live Google account and browser session,
which isn't available in the environment I built this in). Test it on a
copy of a real doc before relying on it — the underlying APIs
(`getAltDescription`/`setAltDescription`, `UrlFetchApp`, `PropertiesService`)
are long-standing and stable, so I'd expect it to work as written, but it
hasn't had the same round-trip verification as the Python tools.

## Accessibility audit — beyond alt text

Alt text is one piece of accessibility. `accessibility_audit.py` (plus the
"Run accessibility audit" mode in the web app, or `--audit` on the CLI)
checks four more things, for PDF/.docx/.pptx:

- **Color contrast** (`contrast_checker.py`) — flags text/background color
  pairs that don't meet WCAG AA. Also usable standalone as a calculator for
  checking any two colors, or your whole brand palette, before they go into
  a template. Only catches explicitly-set colors in docx/pptx (can't see
  theme-inherited ones) — **not yet built for PDF's text colors specifically**.
- **Heading structure** (`heading_checker.py`) — skipped heading levels,
  missing top-level heading, unstyled paragraphs that look like headings
  (Word/PDF); missing/duplicate slide titles (PowerPoint).
- **Table headers** (`table_checker.py`) — tables with no header row/column
  marked, so a screen reader can't announce what a cell means. Confirmed
  end-to-end that Word's "repeat header row" setting survives export into a
  real `/TH` tag in the PDF.
- **Reading order** (`reading_order_checker.py`) — PDF: compares the tag
  order against each tagged span's actual position on the page, flags
  backward jumps. Word: flags floating/anchored content (no guaranteed
  position in reading order). PowerPoint: flags slides where shape XML
  order diverges from visual top-to-bottom layout.

All four are checks, not fixes — deciding the *correct* heading level, table
structure, or reading order needs a human looking at the actual document.
Each returns a report; nothing is rewritten automatically. `--force` doesn't
apply here since there's no file being written.

```bash
python alt_text_cli.py input.docx --audit
python alt_text_cli.py input.pptx --audit
python alt_text_cli.py input.pdf  --audit
```

## Decorative images — handled automatically during alt text generation

Not every image needs a description — logos, dividers, and background
textures should get **empty** alt text, which is the standard, universally-
supported way to tell a screen reader "skip this." Claude classifies each
image as decorative or meaningful during generation; decorative ones get
empty alt text automatically (shown as "marked decorative" in the report)
instead of a description.

One note on how this is implemented: Word/PowerPoint's newer "Mark as
decorative" checkbox uses internal XML that isn't consistently documented
across versions — even Adobe's own accessibility forums show confusion
about it. Empty alt text is the older, universally-supported technique
(WCAG technique H67) that works reliably everywhere, so that's what's used
here rather than the newer, less certain checkbox-specific markup.



## Current limitations, across the board

- Doesn't create tag/structure metadata where none exists (PDF, mainly).
- PDF: doesn't descend into images nested inside Form XObjects — flagged for manual review.
- Word/PowerPoint: doesn't handle images in headers, footers, or (for Word) text boxes nested in other shapes.
- Color contrast: not yet built for PDF specifically; docx/pptx checks only see explicitly-set colors, not theme-inherited ones.
- Table headers (PDF): checks for the presence of `/TH` cells, not per-cell `/Scope` correctness.
- All four audit checks are best-effort flags for human review, not guaranteed-complete accessibility certification.
