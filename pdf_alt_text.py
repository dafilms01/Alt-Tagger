#!/usr/bin/env python3
"""
pdf_alt_text.py — CLI for generating and injecting alt text into tagged PDFs.
See README.md for the full explanation and setup steps.

USAGE
-----
    python pdf_alt_text.py input.pdf -o output.pdf
    python pdf_alt_text.py input.pdf -o output.pdf --dry-run
    python pdf_alt_text.py input.pdf -o output.pdf --force
"""

import argparse
import json
import os
import sys

from pdf_alt_text_core import process_pdf, DEFAULT_MODEL, NotTaggedPDFError


def main():
    ap = argparse.ArgumentParser(description="Auto-generate alt text for images in tagged PDFs.")
    ap.add_argument("input", help="Input PDF path")
    ap.add_argument("-o", "--output", help="Output PDF path (default: <input>_alt.pdf)")
    ap.add_argument("--model", default=DEFAULT_MODEL, help=f"Claude model to use (default: {DEFAULT_MODEL})")
    ap.add_argument("--force", action="store_true", help="Overwrite existing /Alt text, not just missing ones")
    ap.add_argument("--dry-run", action="store_true", help="Generate a report only, don't write output PDF")
    ap.add_argument("--report", help="Path for JSON report (default: <output>.report.json)")
    args = ap.parse_args()

    output_path = args.output or (os.path.splitext(args.input)[0] + "_alt.pdf")
    report_path = args.report or (output_path + ".report.json")

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key and not args.dry_run:
        print("ERROR: set ANTHROPIC_API_KEY in your environment (or use --dry-run to test extraction only).", file=sys.stderr)
        sys.exit(1)

    def progress(i, total, message):
        print(f"  [{i+1}/{total}] {message}", file=sys.stderr)

    try:
        output_bytes, report = process_pdf(
            args.input, api_key, model=args.model, force=args.force,
            dry_run=args.dry_run, progress_callback=progress,
        )
    except NotTaggedPDFError as e:
        print(f"\n{e}\n", file=sys.stderr)
        sys.exit(2)

    if output_bytes is not None:
        with open(output_path, "wb") as f:
            f.write(output_bytes)
        print(f"\nSaved: {output_path}", file=sys.stderr)

    with open(report_path, "w") as f:
        json.dump(report, f, indent=2)
    print(f"Report: {report_path}", file=sys.stderr)

    written = sum(1 for f in report["figures"] if f["status"] == "alt_text_written")
    skipped = sum(1 for f in report["figures"] if f["status"] == "skipped_has_alt")
    unresolved = sum(1 for f in report["figures"] if f["status"] in
                      ("unresolved_no_image_found", "unsupported_nested_form_xobject", "skipped_no_page_reference"))
    print(f"\nSummary: {written} alt text written, {skipped} already had alt text, {unresolved} need manual review.", file=sys.stderr)


if __name__ == "__main__":
    main()
