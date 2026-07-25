"""
accessibility_audit.py — runs every applicable check (contrast, heading
structure, table headers, reading order) against a document and returns
one consolidated report. Dispatches by file extension.

This complements the alt-text tools (pdf_alt_text_core.py, docx_alt_text.py,
etc.) rather than replacing them — alt text and decorative-image marking
happen during generation; everything here is a read-only audit for a
human to review and fix.
"""

import os

import contrast_checker
import heading_checker
import table_checker
import reading_order_checker

BRAND_COLORS = ["#1A3684"]  # Buoyant blue — extend this list if the palette grows


def audit_docx(input_path):
    return {
        "contrast": contrast_checker.scan_docx(input_path),
        "headings": heading_checker.check_docx_headings(input_path),
        "tables": table_checker.check_docx_tables(input_path),
        "reading_order": reading_order_checker.check_docx_reading_order(input_path),
    }


def audit_pptx(input_path):
    return {
        "contrast": contrast_checker.scan_pptx(input_path),
        "headings": heading_checker.check_pptx_titles(input_path),
        "tables": table_checker.check_pptx_tables(input_path),
        "reading_order": reading_order_checker.check_pptx_reading_order(input_path),
    }


def audit_pdf(input_path):
    return {
        "contrast": [],  # PDF text color extraction isn't wired up yet — see README
        "headings": heading_checker.check_pdf_headings(input_path),
        "tables": table_checker.check_pdf_tables(input_path),
        "reading_order": reading_order_checker.check_pdf_reading_order(input_path),
    }


def audit_file(input_path):
    ext = os.path.splitext(input_path)[1].lower()
    if ext == ".docx":
        return audit_docx(input_path)
    if ext == ".pptx":
        return audit_pptx(input_path)
    if ext == ".pdf":
        return audit_pdf(input_path)
    raise ValueError(f"Unsupported file type for audit: {ext}")


def summarize(report):
    """Flatten the report into a single ordered list of (category, finding) pairs,
    plus a count per category — handy for both CLI printing and the web UI."""
    flat = []
    counts = {}
    for category, findings in report.items():
        counts[category] = len(findings)
        for f in findings:
            flat.append((category, f))
    return flat, counts
