"""
streamlit_app.py — team web interface for the alt text tool and
accessibility audit.

Alt text: PDF (tagged only), Word (.docx), PowerPoint (.pptx), images
(.jpg/.png). Google Docs isn't in here — that one runs as a Google Apps
Script inside Docs itself; see google_docs_alt_text.gs.

Audit: contrast, heading structure, table headers, reading order — for
PDF/.docx/.pptx. Doesn't need an API key; it's all local checks, no
Claude calls involved.

Run locally:
    streamlit run streamlit_app.py

Deploy: see README.md — Streamlit Community Cloud is the fastest path.
"""

import json
import os

import streamlit as st

from pdf_alt_text_core import process_pdf, NotTaggedPDFError
from docx_alt_text import process_docx
from pptx_alt_text import process_pptx
from image_alt_text import process_image, EXIFTOOL_AVAILABLE
from claude_alt_text import DEFAULT_MODEL
from accessibility_audit import audit_file, summarize

st.set_page_config(page_title="Alt Text Tool", page_icon="📄", layout="centered")

# --- Simple password gate -------------------------------------------------
required_password = st.secrets.get("app_password") if hasattr(st, "secrets") else None
if required_password:
    if "authed" not in st.session_state:
        st.session_state.authed = False
    if not st.session_state.authed:
        st.title("📄 Alt Text Tool")
        pw = st.text_input("Team password", type="password")
        if st.button("Enter"):
            if pw == required_password:
                st.session_state.authed = True
                st.rerun()
            else:
                st.error("Incorrect password.")
        st.stop()

# --- Main app --------------------------------------------------------------

st.title("📄 Alt Text Tool")

mode = st.radio(
    "What do you want to do?",
    ["Generate alt text", "Run accessibility audit"],
    horizontal=True,
)

api_key = os.environ.get("ANTHROPIC_API_KEY") or (st.secrets.get("anthropic_api_key") if hasattr(st, "secrets") else None)

AUDIT_CATEGORY_LABELS = {
    "contrast": "Color contrast",
    "headings": "Heading structure",
    "tables": "Table headers",
    "reading_order": "Reading order",
}


def describe_alt_entry(entry):
    status = entry["status"]
    if status in ("alt_text_written", "alt_text_written_and_embedded"):
        return f"✅ New alt text: {entry.get('new_alt')}"
    if status == "marked_decorative":
        return "🔲 Marked decorative (empty alt text — screen readers will skip it)"
    if status == "alt_text_generated_not_embedded":
        return f"✅ Generated (not embedded — exiftool unavailable): {entry.get('new_alt')}"
    if status == "skipped_has_alt":
        return f"⏭️ Already has alt text: {entry.get('existing_alt')}"
    if status == "dry_run_would_generate":
        size = entry.get("image_size")
        size_str = f" ({size[0]}×{size[1]}px)" if size else ""
        return f"👀 Image found{size_str} — alt text will be generated when you turn off Preview mode"
    if status == "unresolved_no_image_found":
        return "⚠️ Couldn't locate the image behind this tag — needs manual review"
    if status == "unsupported_nested_form_xobject":
        return "⚠️ Image is nested inside a Form XObject (not supported yet) — needs manual review"
    if status == "skipped_no_page_reference":
        return "⚠️ No page reference found for this tag — needs manual review"
    if status in ("error_generating_alt_text", "error_reading_image"):
        return f"❌ Error: {entry.get('error')}"
    return status.replace("_", " ")


# =============================================================================
# MODE: Generate alt text
# =============================================================================

if mode == "Generate alt text":
    st.caption(
        "Generates and injects alt text for images in PDFs, Word docs, PowerPoint "
        "decks, and standalone images."
    )

    with st.expander("What's supported, and what's not"):
        st.markdown(
            "- **PDF**: must already be a *tagged* PDF (has an accessibility structure "
            "tree). Enable tagging on export from Word/InDesign, or Google Docs tags "
            "automatically. Untagged PDFs are rejected with an explanation.\n"
            "- **Word (.docx)**: works on inline and floating images.\n"
            "- **PowerPoint (.pptx)**: works on pictures, including ones inside grouped shapes.\n"
            "- **Images (.jpg/.png)**: alt text is generated either way; it's embedded "
            "as IPTC metadata (readable by Photoshop, some CMSs/WordPress) only if "
            + ("this deployment has exiftool installed (it does)." if EXIFTOOL_AVAILABLE
               else "exiftool is installed on this deployment (it currently isn't — "
                    "generated text will still show in the report to copy/paste manually).") + "\n"
            "- Purely decorative images (logos, dividers) are detected automatically and "
            "given empty alt text rather than a description — that's the correct, "
            "standard way to tell a screen reader to skip them.\n"
            "- **Google Docs (native, not exported)**: not handled by this app — that "
            "one runs as a Google Apps Script inside Docs itself. Ask if you need the setup steps."
        )

    if not api_key:
        st.warning("No ANTHROPIC_API_KEY configured for this app — ask whoever manages the deployment to set it.")

    uploaded = st.file_uploader("Upload a file", type=["pdf", "docx", "pptx", "jpg", "jpeg", "png"], key="alt_text_uploader")

    col1, col2 = st.columns(2)
    with col1:
        force = st.checkbox("Overwrite existing alt text", value=False,
                             help="By default, images/figures that already have real alt text are left alone.")
    with col2:
        dry_run = st.checkbox("Preview only (don't generate yet)", value=False,
                               help="Check how many images would be processed without calling the API.")

    if uploaded and st.button("Run", type="primary", disabled=not api_key and not dry_run):
        ext = os.path.splitext(uploaded.name)[1].lower()
        tmp_path = f"/tmp/{uploaded.name}"
        with open(tmp_path, "wb") as f:
            f.write(uploaded.getvalue())

        progress_bar = st.progress(0.0)
        status_area = st.empty()
        log_lines = []

        def progress_callback(i, total, message):
            progress_bar.progress((i + 1) / max(total, 1))
            log_lines.append(f"[{i+1}/{total}] {message}")
            status_area.code("\n".join(log_lines[-8:]))

        output_bytes = None
        report = None
        error_message = None

        try:
            with st.spinner("Processing..."):
                if ext == ".pdf":
                    try:
                        output_bytes, report = process_pdf(
                            tmp_path, api_key, model=DEFAULT_MODEL, force=force,
                            dry_run=dry_run, progress_callback=progress_callback,
                        )
                    except NotTaggedPDFError as e:
                        error_message = str(e)
                elif ext == ".docx":
                    output_bytes, report = process_docx(
                        tmp_path, api_key, model=DEFAULT_MODEL, force=force,
                        dry_run=dry_run, progress_callback=progress_callback,
                    )
                elif ext == ".pptx":
                    output_bytes, report = process_pptx(
                        tmp_path, api_key, model=DEFAULT_MODEL, force=force,
                        dry_run=dry_run, progress_callback=progress_callback,
                    )
                elif ext in (".jpg", ".jpeg", ".png"):
                    output_bytes, report = process_image(
                        tmp_path, api_key, model=DEFAULT_MODEL, dry_run=dry_run, force=force,
                    )
                else:
                    error_message = f"Unsupported file type: {ext}"
        finally:
            os.remove(tmp_path)

        if error_message:
            st.error(error_message)
            st.stop()

        written = sum(1 for f in report["figures"] if f["status"] in
                      ("alt_text_written", "alt_text_written_and_embedded", "alt_text_generated_not_embedded"))
        decorative = sum(1 for f in report["figures"] if f["status"] == "marked_decorative")
        skipped = sum(1 for f in report["figures"] if f["status"] == "skipped_has_alt")
        needs_review = sum(1 for f in report["figures"] if f["status"] in
                            ("unresolved_no_image_found", "unsupported_nested_form_xobject",
                             "skipped_no_page_reference", "error_generating_alt_text", "error_reading_image"))

        st.success(f"Done — {report['total_figures']} image(s) found.")
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Alt text written", written)
        m2.metric("Marked decorative", decorative)
        m3.metric("Already had alt text", skipped)
        m4.metric("Needs manual review", needs_review)

        st.subheader("Details")
        for entry in report["figures"]:
            slide_prefix = f"Slide {entry['slide']}, " if "slide" in entry else ""
            st.write(f"**{slide_prefix}Item {entry['index'] + 1}** — {describe_alt_entry(entry)}")

        if output_bytes:
            base_name = os.path.splitext(uploaded.name)[0]
            st.download_button(
                f"Download {ext} with alt text",
                data=output_bytes,
                file_name=f"{base_name}_alt{ext}",
                mime="application/octet-stream",
            )

        st.download_button(
            "Download report (JSON)",
            data=json.dumps(report, indent=2),
            file_name=f"{os.path.splitext(uploaded.name)[0]}_report.json",
            mime="application/json",
        )

        st.caption(
            "⚠️ Review before sending: confirm nothing was misread, and double-check "
            "anything marked decorative is actually decorative."
        )

# =============================================================================
# MODE: Accessibility audit
# =============================================================================

else:
    st.caption(
        "Checks a document for the accessibility issues alt text alone doesn't cover: "
        "color contrast, heading structure, table headers, and reading order. Read-only "
        "— it reports problems for you to fix, it doesn't change the file. No API key needed."
    )

    with st.expander("What's checked, and what's not"):
        st.markdown(
            "- **Color contrast**: flags text/background color pairs that don't meet "
            "WCAG AA. Only catches *explicitly* set colors — can't see colors inherited "
            "from a theme. **PDF isn't covered yet** for this check specifically.\n"
            "- **Heading structure**: skipped heading levels, missing a top-level "
            "heading, paragraphs that look like headings but aren't styled as one "
            "(Word/PDF); missing or duplicate slide titles (PowerPoint).\n"
            "- **Table headers**: tables with no header row/column marked, so a screen "
            "reader can't announce what a cell means.\n"
            "- **Reading order**: places where the order a screen reader announces "
            "content diverges from visual layout — floating images (Word), shape order "
            "vs. visual position (PowerPoint), tag order vs. position on the page (PDF).\n\n"
            "Every finding needs a human decision — this flags problems, it doesn't "
            "auto-fix them."
        )

    uploaded_audit = st.file_uploader("Upload a file to audit", type=["pdf", "docx", "pptx"], key="audit_uploader")

    if uploaded_audit and st.button("Run Audit", type="primary"):
        ext = os.path.splitext(uploaded_audit.name)[1].lower()
        tmp_path = f"/tmp/{uploaded_audit.name}"
        with open(tmp_path, "wb") as f:
            f.write(uploaded_audit.getvalue())

        try:
            with st.spinner("Auditing..."):
                report = audit_file(tmp_path)
        except Exception as e:
            st.error(f"Couldn't complete the audit: {e}")
            st.stop()
        finally:
            os.remove(tmp_path)

        flat, counts = summarize(report)
        total_findings = sum(counts.values())

        if total_findings == 0:
            st.success("No issues found in any of the checks run.")
        else:
            st.warning(f"{total_findings} finding(s) across {sum(1 for c in counts.values() if c > 0)} categor(y/ies).")

        cols = st.columns(len(counts))
        for col, (category, count) in zip(cols, counts.items()):
            col.metric(AUDIT_CATEGORY_LABELS.get(category, category), count)

        for category, findings in report.items():
            if not findings:
                continue
            st.subheader(AUDIT_CATEGORY_LABELS.get(category, category))
            for f in findings:
                loc = f.get("location", "")
                detail = f.get("detail", "")
                if f.get("type") == "untagged_pdf":
                    st.info(f"**{loc}**: {detail}")
                elif "ratio" in f:
                    status_icon = "✅" if f.get("passes_aa") else "❌"
                    st.write(f"{status_icon} **{loc}** — \"{f.get('text', '')}\": "
                             f"{f['foreground']} on {f['background']}, ratio {f['ratio']} "
                             f"({'passes' if f.get('passes_aa') else 'fails'} AA)")
                elif f.get("status") == "unchecked_no_explicit_background":
                    st.caption(f"ℹ️ **{loc}** — text color {f.get('foreground')} set, but no "
                               f"explicit background to check against (likely fine)")
                else:
                    st.write(f"⚠️ **{loc}** — {detail}")

        st.download_button(
            "Download full audit report (JSON)",
            data=json.dumps(report, indent=2),
            file_name=f"{os.path.splitext(uploaded_audit.name)[0]}_audit.json",
            mime="application/json",
        )
