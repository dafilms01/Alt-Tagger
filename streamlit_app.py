"""
streamlit_app.py — team web interface for the PDF alt text tool.

Run locally:
    streamlit run streamlit_app.py

Deploy: see README.md — Streamlit Community Cloud is the fastest path.
"""

import io
import json
import os

import streamlit as st

from pdf_alt_text_core import process_pdf, DEFAULT_MODEL, NotTaggedPDFError

st.set_page_config(page_title="PDF Alt Text Tool", page_icon="📄", layout="centered")

# --- Simple password gate -------------------------------------------------
# Set a value for `app_password` in Streamlit's Secrets to require it.
# Without a secret configured, the app runs open (fine for local/internal use).
required_password = st.secrets.get("app_password") if hasattr(st, "secrets") else None
if required_password:
    if "authed" not in st.session_state:
        st.session_state.authed = False
    if not st.session_state.authed:
        st.title("📄 PDF Alt Text Tool")
        pw = st.text_input("Team password", type="password")
        if st.button("Enter"):
            if pw == required_password:
                st.session_state.authed = True
                st.rerun()
            else:
                st.error("Incorrect password.")
        st.stop()

# --- Main app --------------------------------------------------------------

st.title("📄 PDF Alt Text Tool")
st.caption(
    "Generates and injects alt text for images in a **tagged** PDF. "
    "Doesn't work on untagged PDFs — see the note below if yours gets rejected."
)

with st.expander("Is my PDF tagged? What if it isn't?"):
    st.markdown(
        "- **Word / Google Docs**: enable accessibility tagging on export, "
        "or run *Check Accessibility* before exporting to PDF.\n"
        "- **InDesign**: check *Create Tagged PDF* in the export dialog.\n"
        "- **Already a finished PDF with no tags**: this tool can't fix that — "
        "it needs full remediation (e.g. in Acrobat Pro), or a re-export from "
        "the original source file with tagging turned on."
    )

api_key = os.environ.get("ANTHROPIC_API_KEY") or (st.secrets.get("anthropic_api_key") if hasattr(st, "secrets") else None)
if not api_key:
    st.warning("No ANTHROPIC_API_KEY configured for this app — ask whoever manages the deployment to set it.")

uploaded = st.file_uploader("Upload a PDF", type="pdf")

col1, col2 = st.columns(2)
with col1:
    force = st.checkbox("Overwrite existing alt text", value=False,
                         help="By default, images that already have alt text are left alone.")
with col2:
    dry_run = st.checkbox("Preview only (don't generate yet)", value=False,
                           help="Check how many images would be processed without calling the API.")

if uploaded and st.button("Run", type="primary", disabled=not api_key and not dry_run):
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

    try:
        with st.spinner("Processing..."):
            output_bytes, report = process_pdf(
                tmp_path, api_key, model=DEFAULT_MODEL, force=force,
                dry_run=dry_run, progress_callback=progress_callback,
            )
    except NotTaggedPDFError as e:
        st.error(str(e))
        st.stop()
    finally:
        os.remove(tmp_path)

    written = sum(1 for f in report["figures"] if f["status"] == "alt_text_written")
    skipped = sum(1 for f in report["figures"] if f["status"] == "skipped_has_alt")
    needs_review = sum(1 for f in report["figures"] if f["status"] in
                        ("unresolved_no_image_found", "unsupported_nested_form_xobject", "skipped_no_page_reference"))

    st.success(f"Done — {report['total_figures']} figure(s) found.")
    m1, m2, m3 = st.columns(3)
    m1.metric("Alt text written", written)
    m2.metric("Already had alt text", skipped)
    m3.metric("Needs manual review", needs_review)

    def describe_entry(entry):
        status = entry["status"]
        if status == "alt_text_written":
            return f"✅ New alt text: {entry.get('new_alt')}"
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
        if status == "error_generating_alt_text":
            return f"❌ Error: {entry.get('error')}"
        return status.replace("_", " ")

    st.subheader("Details")
    for entry in report["figures"]:
        st.write(f"**Figure {entry['index'] + 1}** — {describe_entry(entry)}")

    if output_bytes:
        base_name = os.path.splitext(uploaded.name)[0]
        st.download_button(
            "Download PDF with alt text",
            data=output_bytes,
            file_name=f"{base_name}_alt.pdf",
            mime="application/pdf",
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
