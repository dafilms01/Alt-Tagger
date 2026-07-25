"""
heading_checker.py — flags heading-structure problems. This is a CHECK,
not an auto-fixer: deciding what a paragraph's "correct" heading level
should be requires human judgment about the document's actual outline,
so this reports problems for a person to fix rather than guessing.

Covers:
- Word (.docx): heading style usage, skipped levels, missing H1,
  paragraphs that look like headings but aren't styled as one.
- PowerPoint (.pptx): missing/empty slide titles (the deck equivalent
  of headings — screen reader users navigate slide-to-slide by title).
- PDF: Hn tags in the structure tree, skipped levels, missing headings
  entirely in a multi-page text-heavy document.
"""

import re


def _heading_level(style_name):
    """Return an int heading level from a style name like 'Heading 2', or None."""
    if not style_name:
        return None
    m = re.match(r"^Heading\s*(\d)$", style_name.strip(), re.IGNORECASE)
    return int(m.group(1)) if m else (0 if style_name.strip().lower() == "title" else None)


def check_docx_headings(input_path):
    from docx import Document

    doc = Document(input_path)
    findings = []
    seen_levels = []
    has_h1 = False

    for p_idx, para in enumerate(doc.paragraphs):
        text = para.text.strip()
        level = _heading_level(para.style.name if para.style else None)

        if level is not None:
            if level == 1:
                has_h1 = True
            if seen_levels and level > seen_levels[-1] + 1:
                findings.append({
                    "type": "skipped_level",
                    "location": f"paragraph {p_idx + 1}",
                    "text": text[:60],
                    "detail": f"jumps from Heading {seen_levels[-1]} to Heading {level} — "
                              f"screen reader users lose the outline structure in between",
                })
            seen_levels.append(level)
            continue

        # Heuristic: does this look like an unstyled heading?
        if text and len(text) < 80 and not text.endswith((".", ",", ";", ":")):
            runs_bold = [r.bold for r in para.runs if r.text.strip()]
            if runs_bold and all(runs_bold):
                findings.append({
                    "type": "possible_unstyled_heading",
                    "location": f"paragraph {p_idx + 1}",
                    "text": text[:60],
                    "detail": "short, bold, no ending punctuation — may be a heading that "
                              "isn't using a real Heading style, so it won't show up in navigation",
                })

    if not has_h1 and any(_heading_level(p.style.name if p.style else None) for p in doc.paragraphs):
        findings.append({
            "type": "missing_h1",
            "location": "document",
            "detail": "document uses heading styles but has no Heading 1 — "
                      "there's no top-level entry point to the outline",
        })

    return findings


def check_pptx_titles(input_path):
    from pptx import Presentation
    from pptx.util import Pt

    prs = Presentation(input_path)
    findings = []
    seen_titles = {}

    for s_idx, slide in enumerate(prs.slides):
        title_shape = None
        for shape in slide.shapes:
            if shape.is_placeholder and shape.placeholder_format.idx == 0:
                title_shape = shape
                break
            if shape.has_text_frame and getattr(shape, "is_placeholder", False):
                try:
                    from pptx.enum.shapes import PP_PLACEHOLDER
                    if shape.placeholder_format.type in (PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE):
                        title_shape = shape
                        break
                except Exception:
                    pass

        title_text = title_shape.text_frame.text.strip() if (title_shape and title_shape.has_text_frame) else ""

        if not title_shape:
            findings.append({
                "type": "no_title_placeholder",
                "location": f"slide {s_idx + 1}",
                "detail": "no title placeholder at all — screen reader users navigating "
                          "slide-to-slide by title will hear nothing to distinguish this slide",
            })
        elif not title_text:
            findings.append({
                "type": "empty_title",
                "location": f"slide {s_idx + 1}",
                "detail": "title placeholder exists but is empty",
            })
        else:
            if title_text in seen_titles:
                findings.append({
                    "type": "duplicate_title",
                    "location": f"slide {s_idx + 1}",
                    "detail": f"same title as slide {seen_titles[title_text] + 1}: \"{title_text[:60]}\"",
                })
            seen_titles[title_text] = s_idx

    return findings


def check_pdf_headings(input_path):
    import pikepdf
    from pikepdf import Name

    pdf = pikepdf.open(input_path)
    if "/StructTreeRoot" not in pdf.Root:
        return [{"type": "untagged_pdf", "location": "document",
                 "detail": "PDF has no structure tree — heading structure can't be checked at all"}]

    findings = []
    seen_levels = []
    heading_count = 0

    def walk(node):
        nonlocal heading_count
        if isinstance(node, pikepdf.Array):
            for n in node:
                walk(n)
            return
        if not isinstance(node, pikepdf.Dictionary):
            return
        s = node.get("/S")
        if s is not None:
            m = re.match(r"^H(\d)$", str(s).lstrip("/"))
            if m:
                level = int(m.group(1))
                heading_count += 1
                if seen_levels and level > seen_levels[-1] + 1:
                    findings.append({
                        "type": "skipped_level",
                        "location": "structure tree",
                        "detail": f"jumps from H{seen_levels[-1]} to H{level}",
                    })
                seen_levels.append(level)
        k = node.get("/K")
        if k is not None:
            walk(k)

    walk(pdf.Root.StructTreeRoot.K)

    if heading_count == 0:
        page_count = len(pdf.pages)
        if page_count > 1:
            findings.append({
                "type": "no_headings_found",
                "location": "document",
                "detail": f"no H1-H6 tags found anywhere in a {page_count}-page document — "
                          "if this has section breaks, they aren't marked as headings",
            })

    return findings
