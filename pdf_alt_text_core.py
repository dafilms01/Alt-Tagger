"""
pdf_alt_text_core.py — shared logic for finding /Figure tags in a tagged PDF,
resolving them to embedded images, and writing Claude-generated alt text
back into the PDF's structure tree.

Used by both pdf_alt_text.py (CLI) and streamlit_app.py (team web UI).
"""

import base64
import io
import os

import pikepdf
from pikepdf import Name, parse_content_stream
from PIL import Image

DEFAULT_MODEL = "claude-sonnet-5"

ALT_TEXT_PROMPT = """You are writing alt text for an image embedded in a professional document, for screen-reader users.

Context — nearby page text (may be partial or unrelated to the image itself):
---
{context}
---

Write ONE alt text description for the attached image. Requirements:
- Plain, concrete description of what's shown — no "image of" / "picture of" preamble.
- If it's a photo: describe the subject and relevant action/setting.
- If it's a chart, graph, or diagram: describe the TYPE and the key takeaway/trend, not just "a chart."
- If it's a logo or purely decorative graphic: say so plainly (e.g. "Company logo") — don't over-describe it.
- One to two sentences. Under 150 characters if possible, never more than 300.
- No markdown, no quotation marks, plain text only.

Respond with ONLY the alt text, nothing else."""


class NotTaggedPDFError(Exception):
    """Raised when the PDF has no /StructTreeRoot at all."""
    pass


# ---------------------------------------------------------------------------
# Structure-tree walking (unchanged logic from the CLI version)
# ---------------------------------------------------------------------------

def collect_mcids(k_node):
    mcids = []

    def _collect(node):
        if isinstance(node, pikepdf.Array):
            for item in node:
                _collect(item)
        elif isinstance(node, int):
            mcids.append(int(node))
        elif isinstance(node, pikepdf.Dictionary):
            if node.get("/Type") == Name.MCR and "/MCID" in node:
                mcids.append(int(node.MCID))

    _collect(k_node)
    return mcids


def find_objr(k_node):
    found = []

    def _collect(node):
        if isinstance(node, pikepdf.Array):
            for item in node:
                _collect(item)
        elif isinstance(node, pikepdf.Dictionary):
            if node.get("/Type") == Name.OBJR and "/Obj" in node:
                found.append(node.Obj)

    _collect(k_node)
    return found[0] if found else None


def find_figures(node, page_stack, out):
    if isinstance(node, pikepdf.Array):
        for item in node:
            find_figures(item, page_stack, out)
        return
    if not isinstance(node, pikepdf.Dictionary):
        return

    pg = node.get("/Pg")
    current_page = pg if pg is not None else (page_stack[-1] if page_stack else None)
    new_stack = page_stack + [current_page]

    if node.get("/S") == Name.Figure:
        out.append({"elem": node, "page": current_page})

    k = node.get("/K")
    if k is not None:
        find_figures(k, new_stack, out)


def find_xobject_by_mcid(page, target_mcids):
    if not target_mcids:
        return None
    try:
        instructions = parse_content_stream(page)
    except Exception:
        return None

    mc_stack = []
    found = None
    for instr in instructions:
        op = str(instr.operator)
        if op == "BDC":
            mcid = None
            if len(instr.operands) > 1:
                props = instr.operands[1]
                if isinstance(props, pikepdf.Dictionary) and "/MCID" in props:
                    mcid = int(props.MCID)
            mc_stack.append(mcid)
        elif op == "BMC":
            mc_stack.append(None)
        elif op == "EMC":
            if mc_stack:
                mc_stack.pop()
        elif op == "Do":
            active = [m for m in mc_stack if m is not None]
            if active and active[-1] in target_mcids:
                found = str(instr.operands[0])
    return found


def extract_image(xobject):
    subtype = xobject.get("/Subtype")
    if subtype != Name.Image:
        return None
    pdfimg = pikepdf.PdfImage(xobject)
    return pdfimg.as_pil_image()


# ---------------------------------------------------------------------------
# Claude call
# ---------------------------------------------------------------------------

def describe_image(client, model, pil_image, context_text=""):
    buf = io.BytesIO()
    img = pil_image.convert("RGB")
    img.thumbnail((1024, 1024))
    img.save(buf, format="PNG")
    b64 = base64.standard_b64encode(buf.getvalue()).decode("utf-8")

    context_snippet = (context_text or "").strip()[:1500] or "(no surrounding text available)"

    resp = client.messages.create(
        model=model,
        max_tokens=200,
        messages=[{
            "role": "user",
            "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64}},
                {"type": "text", "text": ALT_TEXT_PROMPT.format(context=context_snippet)},
            ],
        }],
    )
    text_parts = [b.text for b in resp.content if getattr(b, "type", None) == "text"]
    return " ".join(text_parts).strip()


# ---------------------------------------------------------------------------
# High-level entry point — used by both the CLI and the web app
# ---------------------------------------------------------------------------

def process_pdf(input_path, api_key, model=DEFAULT_MODEL, force=False,
                 dry_run=False, progress_callback=None):
    """
    Process a tagged PDF end to end.

    progress_callback, if given, is called as progress_callback(i, total, message)
    after each figure is handled — useful for a web UI progress bar.

    Returns (output_pdf_bytes_or_None, report_dict).
    Raises NotTaggedPDFError if the PDF has no structure tree at all.
    """
    pdf = pikepdf.open(input_path)

    if "/StructTreeRoot" not in pdf.Root:
        raise NotTaggedPDFError(
            "This PDF has no structure tree — it isn't a tagged/accessible PDF. "
            "Alt text can't be attached until it's re-exported with tagging enabled "
            "(Word: enable accessibility tagging on export; InDesign: check 'Create "
            "Tagged PDF'). An untagged PDF needs full remediation, which this tool "
            "doesn't do."
        )

    page_text_by_objgen = {}
    try:
        import pdfplumber
        with pdfplumber.open(input_path) as pl_pdf:
            for i, page in enumerate(pdf.pages):
                if i < len(pl_pdf.pages):
                    page_text_by_objgen[page.objgen] = pl_pdf.pages[i].extract_text() or ""
    except Exception:
        pass

    client = None
    if not dry_run:
        import anthropic
        client = anthropic.Anthropic(api_key=api_key)

    figures = []
    find_figures(pdf.Root.StructTreeRoot.K, [], figures)

    report = {"total_figures": len(figures), "figures": []}
    total = len(figures)

    for i, fig in enumerate(figures):
        elem = fig["elem"]
        page = fig["page"]
        entry = {"index": i, "existing_alt": str(elem.get("/Alt")) if "/Alt" in elem else None}

        if page is None:
            entry["status"] = "skipped_no_page_reference"
            report["figures"].append(entry)
            if progress_callback:
                progress_callback(i, total, "no page reference — skipped")
            continue

        has_alt = "/Alt" in elem and str(elem.Alt).strip() != ""
        if has_alt and not force:
            entry["status"] = "skipped_has_alt"
            report["figures"].append(entry)
            if progress_callback:
                progress_callback(i, total, "already has alt text — skipped")
            continue

        k_node = elem.get("/K")
        xobject = None
        objr = find_objr(k_node)
        if objr is not None:
            xobject = objr
        else:
            mcids = collect_mcids(k_node)
            xobj_name = find_xobject_by_mcid(page, mcids)
            if xobj_name and xobj_name in page.get("/Resources", {}).get("/XObject", {}):
                xobject = page.Resources.XObject[xobj_name]

        if xobject is None:
            entry["status"] = "unresolved_no_image_found"
            report["figures"].append(entry)
            if progress_callback:
                progress_callback(i, total, "could not resolve image — skipped")
            continue

        pil_image = extract_image(xobject)
        if pil_image is None:
            entry["status"] = "unsupported_nested_form_xobject"
            report["figures"].append(entry)
            if progress_callback:
                progress_callback(i, total, "nested Form XObject — not supported")
            continue

        context = page_text_by_objgen.get(page.objgen, "")

        if dry_run:
            entry["status"] = "dry_run_would_generate"
            entry["image_size"] = list(pil_image.size)
            report["figures"].append(entry)
            if progress_callback:
                progress_callback(i, total, f"found image {pil_image.size} (dry run)")
            continue

        try:
            alt_text = describe_image(client, model, pil_image, context)
        except Exception as e:
            entry["status"] = "error_generating_alt_text"
            entry["error"] = str(e)
            report["figures"].append(entry)
            if progress_callback:
                progress_callback(i, total, f"error: {e}")
            continue

        elem.Alt = pikepdf.String(alt_text)
        entry["status"] = "alt_text_written"
        entry["new_alt"] = alt_text
        report["figures"].append(entry)
        if progress_callback:
            progress_callback(i, total, f"alt text: {alt_text}")

    if dry_run:
        return None, report

    out_buf = io.BytesIO()
    pdf.save(out_buf)
    return out_buf.getvalue(), report
