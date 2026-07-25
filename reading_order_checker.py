"""
reading_order_checker.py — flags likely reading-order problems: places
where the order a screen reader will announce content diverges from
the order a sighted reader would naturally follow.

This is a CHECK, not an auto-fixer — reordering tagged content or shape
z-order automatically risks breaking a layout that was actually fine;
a human needs to look at each flagged spot and decide.

- PDF: compares the structure tree's tag order for each page against
  each tagged span's actual vertical position on the page (via
  pdfplumber, which exposes MCID + position per character). Flags
  significant backward jumps.
- Word (.docx): floating/anchored images and text boxes don't have a
  guaranteed position in the reading order the way inline content does
  — flags their presence rather than trying to judge if it's a problem.
- PowerPoint (.pptx): screen readers read shapes in their underlying
  XML/tab order, which is often just "the order they were added" —
  frequently different from left-to-right, top-to-bottom visual layout.
  Flags slides where those two orders diverge.
"""

import re


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------

def check_pdf_reading_order(input_path, jump_threshold_pt=50):
    import pikepdf
    import pdfplumber

    pdf = pikepdf.open(input_path)
    if "/StructTreeRoot" not in pdf.Root:
        return [{"type": "untagged_pdf", "location": "document",
                 "detail": "PDF has no structure tree — reading order can't be checked at all"}]

    # Tag-order MCID sequence, per page (identified by objgen).
    page_mcid_order = {}

    def walk(node, current_page):
        if isinstance(node, int):
            page_mcid_order.setdefault(current_page.objgen if current_page else None, []).append(node)
            return
        if isinstance(node, pikepdf.Array):
            for n in node:
                walk(n, current_page)
            return
        if not isinstance(node, pikepdf.Dictionary):
            return
        pg = node.get("/Pg", current_page)
        k = node.get("/K")
        if k is not None:
            walk(k, pg)

    walk(pdf.Root.StructTreeRoot.K, None)

    findings = []
    with pdfplumber.open(input_path) as plumber_pdf:
        for page_idx, pikepdf_page in enumerate(pdf.pages):
            objgen = pikepdf_page.objgen
            mcid_order = page_mcid_order.get(objgen)
            if not mcid_order:
                continue

            plumber_page = plumber_pdf.pages[page_idx]
            mcid_positions = {}
            for char in plumber_page.chars:
                mcid = char.get("mcid")
                if mcid is None:
                    continue
                mcid_positions.setdefault(mcid, []).append(char["top"])

            mcid_top = {m: min(tops) for m, tops in mcid_positions.items()}

            prev_top = None
            prev_mcid = None
            for mcid in mcid_order:
                top = mcid_top.get(mcid)
                if top is None:
                    continue
                if prev_top is not None and (prev_top - top) > jump_threshold_pt:
                    findings.append({
                        "type": "backward_jump",
                        "location": f"page {page_idx + 1}",
                        "detail": f"tag order goes from content at ~{prev_top:.0f}pt down the page "
                                  f"(MCID {prev_mcid}) back up to ~{top:.0f}pt (MCID {mcid}) — "
                                  "a screen reader will read this out of visual order",
                    })
                prev_top, prev_mcid = top, mcid

    return findings


# ---------------------------------------------------------------------------
# DOCX
# ---------------------------------------------------------------------------

def check_docx_reading_order(input_path):
    from docx import Document
    from docx.oxml.ns import qn

    doc = Document(input_path)
    findings = []

    anchors = doc.element.body.findall(".//" + qn("wp:anchor"))
    for i, anchor in enumerate(anchors):
        docPr = anchor.find(qn("wp:docPr"))
        name = docPr.get("name") if docPr is not None else f"object {i + 1}"
        findings.append({
            "type": "floating_content",
            "location": name,
            "detail": "floating/anchored content doesn't have a guaranteed position in the "
                      "reading order — a screen reader may announce it at an unexpected point "
                      "relative to the surrounding text. Consider changing to inline if the "
                      "position relative to nearby text matters.",
        })

    return findings


# ---------------------------------------------------------------------------
# PPTX
# ---------------------------------------------------------------------------

def check_pptx_reading_order(input_path, overlap_tolerance_pt=5):
    from pptx import Presentation
    from pptx.util import Emu

    prs = Presentation(input_path)
    findings = []

    for s_idx, slide in enumerate(prs.slides):
        shapes_with_text = [
            s for s in slide.shapes
            if s.has_text_frame and s.text_frame.text.strip()
            and s.top is not None and s.left is not None
        ]
        if len(shapes_with_text) < 2:
            continue

        # XML/tab order = the order python-pptx iterates shapes in.
        xml_order = list(shapes_with_text)

        # Visual order = sorted top-to-bottom, then left-to-right, treating
        # shapes within overlap_tolerance of each other's top as the same row.
        def sort_key(s):
            return (round(Emu(s.top).pt / overlap_tolerance_pt), Emu(s.left).pt)

        visual_order = sorted(shapes_with_text, key=sort_key)

        if [s.shape_id for s in xml_order] != [s.shape_id for s in visual_order]:
            xml_names = [s.name for s in xml_order]
            visual_names = [s.name for s in visual_order]
            findings.append({
                "type": "order_mismatch",
                "location": f"slide {s_idx + 1}",
                "detail": f"reading order (as added): {xml_names} — visual top-to-bottom order: "
                          f"{visual_names}. A screen reader follows the first sequence.",
            })

    return findings
