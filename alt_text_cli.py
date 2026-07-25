#!/usr/bin/env python3
"""
alt_text_cli.py — command-line tool for generating and injecting alt text
into PDFs, Word docs, PowerPoint decks, and standalone images.

Google Docs (native) isn't handled here — see google_docs_alt_text.gs.

USAGE
-----
    python alt_text_cli.py input.pdf  -o output.pdf
    python alt_text_cli.py input.docx -o output.docx
    python alt_text_cli.py input.pptx -o output.pptx
    python alt_text_cli.py input.jpg  -o output.jpg

    --dry-run    preview only, don't write output or call the API
    --force      overwrite existing alt text, not just missing/placeholder text
"""

import argparse
import json
import os
import sys

from pdf_alt_text_core import process_pdf, DEFAULT_MODEL, NotTaggedPDFError
from docx_alt_text import process_docx
from pptx_alt_text import process_pptx
from image_alt_text import process_image
from accessibility_audit import audit_file, summarize


SUPPORTED_EXTS = {".pdf", ".docx", ".pptx", ".jpg", ".jpeg", ".png"}
AUDIT_EXTS = {".pdf", ".docx", ".pptx"}


def main():
    ap = argparse.ArgumentParser(description="Generate and inject alt text for images.")
    ap.add_argument("input", help="Input file (.pdf, .docx, .pptx, .jpg, .png)")
    ap.add_argument("-o", "--output", help="Output file path (default: <input>_alt.<ext>)")
    ap.add_argument("--model", default=DEFAULT_MODEL, help=f"Claude model to use (default: {DEFAULT_MODEL})")
    ap.add_argument("--force", action="store_true", help="Overwrite existing alt text, not just missing ones")
    ap.add_argument("--dry-run", action="store_true", help="Generate a report only, don't write output")
    ap.add_argument("--report", help="Path for JSON report (default: <output>.report.json)")
    ap.add_argument("--audit", action="store_true",
                    help="Run the accessibility audit (contrast, headings, tables, reading order) "
                         "instead of generating alt text")
    args = ap.parse_args()

    ext = os.path.splitext(args.input)[1].lower()

    if args.audit:
        if ext not in AUDIT_EXTS:
            print(f"ERROR: audit not supported for '{ext}'. Supported: {', '.join(sorted(AUDIT_EXTS))}", file=sys.stderr)
            sys.exit(1)
        report = audit_file(args.input)
        flat, counts = summarize(report)
        print(f"Accessibility audit for {args.input}\n", file=sys.stderr)
        for category, count in counts.items():
            print(f"  {category}: {count} finding(s)", file=sys.stderr)
        print(file=sys.stderr)
        for category, finding in flat:
            loc = finding.get("location", "")
            detail = finding.get("detail", "")
            print(f"[{category}] {loc}: {detail}", file=sys.stderr)
        report_path = args.report or (os.path.splitext(args.input)[0] + "_audit.json")
        with open(report_path, "w") as f:
            json.dump(report, f, indent=2)
        print(f"\nFull report: {report_path}", file=sys.stderr)
        return
    if ext not in SUPPORTED_EXTS:
        print(f"ERROR: unsupported file type '{ext}'. Supported: {', '.join(sorted(SUPPORTED_EXTS))}", file=sys.stderr)
        sys.exit(1)

    output_path = args.output or (os.path.splitext(args.input)[0] + "_alt" + ext)
    report_path = args.report or (output_path + ".report.json")

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key and not args.dry_run:
        print("ERROR: set ANTHROPIC_API_KEY in your environment (or use --dry-run to test extraction only).", file=sys.stderr)
        sys.exit(1)

    def progress(i, total, message):
        print(f"  [{i+1}/{total}] {message}", file=sys.stderr)

    try:
        if ext == ".pdf":
            output_bytes, report = process_pdf(
                args.input, api_key, model=args.model, force=args.force,
                dry_run=args.dry_run, progress_callback=progress,
            )
        elif ext == ".docx":
            output_bytes, report = process_docx(
                args.input, api_key, model=args.model, force=args.force,
                dry_run=args.dry_run, progress_callback=progress,
            )
        elif ext == ".pptx":
            output_bytes, report = process_pptx(
                args.input, api_key, model=args.model, force=args.force,
                dry_run=args.dry_run, progress_callback=progress,
            )
        else:  # image
            output_bytes, report = process_image(
                args.input, api_key, model=args.model, dry_run=args.dry_run, force=args.force,
            )
    except NotTaggedPDFError as e:
        print(f"\n{e}\n", file=sys.stderr)
        sys.exit(2)

    if output_bytes is not None:
        with open(output_path, "wb") as f:
            f.write(output_bytes)
        print(f"\nSaved: {output_path}", file=sys.stderr)
    elif not args.dry_run and ext in (".jpg", ".jpeg", ".png"):
        print("\nNo file written (exiftool unavailable, or alt text already present) — "
              "see the report for generated text to paste manually.", file=sys.stderr)

    with open(report_path, "w") as f:
        json.dump(report, f, indent=2)
    print(f"Report: {report_path}", file=sys.stderr)

    written = sum(1 for f in report["figures"] if f["status"] in
                  ("alt_text_written", "alt_text_written_and_embedded", "alt_text_generated_not_embedded"))
    skipped = sum(1 for f in report["figures"] if f["status"] == "skipped_has_alt")
    needs_review = sum(1 for f in report["figures"] if f["status"] not in
                        ("alt_text_written", "alt_text_written_and_embedded",
                         "alt_text_generated_not_embedded", "skipped_has_alt", "dry_run_would_generate"))
    print(f"\nSummary: {written} alt text written, {skipped} already had alt text, {needs_review} need manual review.", file=sys.stderr)


if __name__ == "__main__":
    main()
