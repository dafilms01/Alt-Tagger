"""
streamlit_app.py — team web interface for the alt text tool.

Supports: PDF (tagged only), Word (.docx), PowerPoint (.pptx), and
standalone images (.jpg/.png). Google Docs isn't in here — that one runs
as a Google Apps Script inside Docs itself; see google_docs_alt_text.gs.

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
        "- **Google Docs (native, not exported)**: not handled by this app — that "
        "one runs as a Google Apps Script inside Docs itself. Ask if you need the setup steps."
    )

api_key = os.environ.get("ANTHROPIC_API_KEY") or (st.secrets.get("anthropic_api_key") if hasattr(st, "secrets") else None)
if not api_key:
    st.warning("No ANTHROPIC_API_KEY configured for this app — ask whoever manages the deployment to set it.")

uploaded = st.file_uploader("Upload a file", type=["pdf", "docx", "pptx", "jpg", "jpeg", "png"])

col1, col2 = st.columns(2)
with col1:
    force = st.checkbox("Overwrite existing alt text", value=False,
                         help="By default, images/figures that already have real alt text are left alone.")
with col2:
    dry_run = st.checkbox("Preview only (don't generate yet)", value=False,
                           help="Check how many images would be processed without calling the API.")


def describe_entry(entry):
    status = entry["status"]
    if status in ("alt_text_written", "alt_text_written_and_embedded"):
        return f"✅ New alt text: {entry.get('new_alt')}"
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
    skipped = sum(1 for f in report["figures"] if f["status"] == "skipped_has_alt")
    needs_review = sum(1 for f in report["figures"] if f["status"] in
                        ("unresolved_no_image_found", "unsupported_nested_form_xobject",
                         "skipped_no_page_reference", "error_generating_alt_text", "error_reading_image"))

    st.success(f"Done — {report['total_figures']} image(s) found.")
    m1, m2, m3 = st.columns(3)
    m1.metric("Alt text written", written)
    m2.metric("Already had alt text", skipped)
    m3.metric("Needs manual review", needs_review)

    st.subheader("Details")
    for entry in report["figures"]:
        slide_prefix = f"Slide {entry['slide']}, " if "slide" in entry else ""
        st.write(f"**{slide_prefix}Item {entry['index'] + 1}** — {describe_entry(entry)}")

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
        "⚠️ Review before sending: confirm nothing was misread, and mark purely "
        "decorative images with empty alt text rather than a generated description."
    )
