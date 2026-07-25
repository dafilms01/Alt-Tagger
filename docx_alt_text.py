"""
docx_alt_text.py — find images in a Word document and write Claude-generated
alt text into the docPr/@descr attribute (the field Word's Accessibility
pane and screen readers read).

Handles both inline images (wp:inline) and floating/anchored images
(wp:anchor) — both use the same docPr + blip structure under the hood.
Does not currently handle images inside headers/footers or text boxes
nested inside other shapes — flagged as a limitation.
"""

import io

from docx import Document
from docx.oxml.ns import qn
from PIL import Image

from claude_alt_text import describe_image, looks_like_placeholder, is_decorative, DEFAULT_MODEL

DRAWING_CONTAINER_TAGS = (qn("wp:inline"), qn("wp:anchor"))


def find_drawings(doc):
    """Return every wp:inline / wp:anchor element in the document body, in order."""
    body = doc.element.body
    drawings = []
    for el in body.iter():
        if el.tag in DRAWING_CONTAINER_TAGS:
            drawings.append(el)
    return drawings


def get_image_part(doc, drawing_el):
    blip = drawing_el.find(".//" + qn("a:blip"))
    if blip is None:
        return None
    rId = blip.get(qn("r:embed"))
    if not rId:
        return None
    try:
        return doc.part.related_parts[rId]
    except KeyError:
        return None


def process_docx(input_path, api_key, model=DEFAULT_MODEL, force=False,
                  dry_run=False, progress_callback=None):
    """
    Returns (output_bytes_or_None, report_dict).
    """
    doc = Document(input_path)
    drawings = find_drawings(doc)

    report = {"total_figures": len(drawings), "figures": []}
    total = len(drawings)

    client = None
    if not dry_run:
        import anthropic
        client = anthropic.Anthropic(api_key=api_key)

    # Gather full document text once, for context — cheap and gives Claude
    # a sense of topic/subject matter even without precise adjacency.
    full_text = "\n".join(p.text for p in doc.paragraphs if p.text.strip())

    for i, drawing in enumerate(drawings):
        docPr = drawing.find(qn("wp:docPr"))
        entry = {"index": i}
        existing_descr = docPr.get("descr") if docPr is not None else None
        entry["existing_alt"] = existing_descr

        has_real_alt = existing_descr and not looks_like_placeholder(existing_descr)
        if has_real_alt and not force:
            entry["status"] = "skipped_has_alt"
            report["figures"].append(entry)
            if progress_callback:
                progress_callback(i, total, "already has alt text — skipped")
            continue

        image_part = get_image_part(doc, drawing)
        if image_part is None:
            entry["status"] = "unresolved_no_image_found"
            report["figures"].append(entry)
            if progress_callback:
                progress_callback(i, total, "could not resolve image — skipped")
            continue

        try:
            pil_image = Image.open(io.BytesIO(image_part.blob))
            pil_image.load()
        except Exception as e:
            entry["status"] = "error_reading_image"
            entry["error"] = str(e)
            report["figures"].append(entry)
            if progress_callback:
                progress_callback(i, total, f"error reading image: {e}")
            continue

        if dry_run:
            entry["status"] = "dry_run_would_generate"
            entry["image_size"] = list(pil_image.size)
            report["figures"].append(entry)
            if progress_callback:
                progress_callback(i, total, f"found image {pil_image.size} (dry run)")
            continue

        try:
            alt_text = describe_image(client, model, pil_image, full_text)
        except Exception as e:
            entry["status"] = "error_generating_alt_text"
            entry["error"] = str(e)
            report["figures"].append(entry)
            if progress_callback:
                progress_callback(i, total, f"error: {e}")
            continue

        if is_decorative(alt_text):
            docPr.set("descr", "")
            entry["status"] = "marked_decorative"
            report["figures"].append(entry)
            if progress_callback:
                progress_callback(i, total, "marked decorative (empty alt text)")
            continue

        docPr.set("descr", alt_text)
        entry["status"] = "alt_text_written"
        entry["new_alt"] = alt_text
        report["figures"].append(entry)
        if progress_callback:
            progress_callback(i, total, f"alt text: {alt_text}")

    if dry_run:
        return None, report

    out_buf = io.BytesIO()
    doc.save(out_buf)
    return out_buf.getvalue(), report
