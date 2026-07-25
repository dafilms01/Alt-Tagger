"""
pptx_alt_text.py — find pictures in a PowerPoint deck and write
Claude-generated alt text into the cNvPr/@descr attribute (the field
PowerPoint's Accessibility pane and screen readers read).

Descends into grouped shapes recursively. Does not currently handle
pictures used as slide backgrounds/fills, or images inside SmartArt —
flagged as a limitation.
"""

import io

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.oxml.ns import qn
from PIL import Image

from claude_alt_text import describe_image, looks_like_placeholder, is_decorative, DEFAULT_MODEL


def iter_pictures(shapes):
    """Recursively yield (shape, slide_text_context) for every picture shape,
    descending into group shapes."""
    for shape in shapes:
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            yield from iter_pictures(shape.shapes)
        elif shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
            yield shape


def slide_text(slide):
    chunks = []
    for shape in slide.shapes:
        if shape.has_text_frame:
            t = shape.text_frame.text.strip()
            if t:
                chunks.append(t)
    return "\n".join(chunks)


def process_pptx(input_path, api_key, model=DEFAULT_MODEL, force=False,
                  dry_run=False, progress_callback=None):
    prs = Presentation(input_path)

    all_pics = []  # (shape, slide_index)
    for s_idx, slide in enumerate(prs.slides):
        for shape in iter_pictures(slide.shapes):
            all_pics.append((shape, s_idx))

    report = {"total_figures": len(all_pics), "figures": []}
    total = len(all_pics)

    client = None
    if not dry_run:
        import anthropic
        client = anthropic.Anthropic(api_key=api_key)

    slide_text_cache = {}

    for i, (shape, s_idx) in enumerate(all_pics):
        cNvPr = shape._element.find(qn("p:nvPicPr")).find(qn("p:cNvPr"))
        entry = {"index": i, "slide": s_idx + 1}
        existing_descr = cNvPr.get("descr") if cNvPr is not None else None
        entry["existing_alt"] = existing_descr

        has_real_alt = existing_descr and not looks_like_placeholder(existing_descr)
        if has_real_alt and not force:
            entry["status"] = "skipped_has_alt"
            report["figures"].append(entry)
            if progress_callback:
                progress_callback(i, total, f"slide {s_idx+1}: already has alt text — skipped")
            continue

        try:
            blob = shape.image.blob
            pil_image = Image.open(io.BytesIO(blob))
            pil_image.load()
        except Exception as e:
            entry["status"] = "error_reading_image"
            entry["error"] = str(e)
            report["figures"].append(entry)
            if progress_callback:
                progress_callback(i, total, f"slide {s_idx+1}: error reading image: {e}")
            continue

        if dry_run:
            entry["status"] = "dry_run_would_generate"
            entry["image_size"] = list(pil_image.size)
            report["figures"].append(entry)
            if progress_callback:
                progress_callback(i, total, f"slide {s_idx+1}: found image {pil_image.size} (dry run)")
            continue

        if s_idx not in slide_text_cache:
            slide_text_cache[s_idx] = slide_text(prs.slides[s_idx])
        context = slide_text_cache[s_idx]

        try:
            alt_text = describe_image(client, model, pil_image, context)
        except Exception as e:
            entry["status"] = "error_generating_alt_text"
            entry["error"] = str(e)
            report["figures"].append(entry)
            if progress_callback:
                progress_callback(i, total, f"slide {s_idx+1}: error: {e}")
            continue

        if is_decorative(alt_text):
            cNvPr.set("descr", "")
            entry["status"] = "marked_decorative"
            report["figures"].append(entry)
            if progress_callback:
                progress_callback(i, total, f"slide {s_idx+1}: marked decorative (empty alt text)")
            continue

        cNvPr.set("descr", alt_text)
        entry["status"] = "alt_text_written"
        entry["new_alt"] = alt_text
        report["figures"].append(entry)
        if progress_callback:
            progress_callback(i, total, f"slide {s_idx+1}: alt text: {alt_text}")

    if dry_run:
        return None, report

    out_buf = io.BytesIO()
    prs.save(out_buf)
    return out_buf.getvalue(), report
