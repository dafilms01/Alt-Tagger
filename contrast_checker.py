"""
contrast_checker.py — WCAG color contrast checking.

Two things in one module:
1. A pure calculator: given any two colors, is the contrast ratio high
   enough for WCAG AA/AAA? Useful on its own for validating a brand
   palette before it goes into templates.
2. A best-effort scanner for docx/pptx that finds EXPLICITLY set text
   colors paired with explicitly set background/fill colors, and flags
   any pairing that fails. This can't see theme-inherited colors (Word/
   PowerPoint themes resolve at render time in ways the file doesn't
   always spell out directly) — it catches direct, explicit color
   choices, which is the common case for anything manually styled.
"""

import re


def _hex_to_rgb(hex_color):
    h = hex_color.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        raise ValueError(f"Not a valid hex color: {hex_color}")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _srgb_to_linear(c):
    c = c / 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def relative_luminance(hex_color):
    r, g, b = _hex_to_rgb(hex_color)
    r, g, b = _srgb_to_linear(r), _srgb_to_linear(g), _srgb_to_linear(b)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(hex_a, hex_b):
    l1 = relative_luminance(hex_a)
    l2 = relative_luminance(hex_b)
    lighter, darker = max(l1, l2), min(l1, l2)
    return (lighter + 0.05) / (darker + 0.05)


def evaluate(hex_fg, hex_bg, large_text=False):
    """
    Returns dict with ratio and pass/fail at AA and AAA.
    'large_text' = 18pt+ (24px+), or 14pt+ (18.66px+) bold — WCAG's
    threshold for the more lenient large-text minimums.
    """
    ratio = contrast_ratio(hex_fg, hex_bg)
    aa_min = 3.0 if large_text else 4.5
    aaa_min = 4.5 if large_text else 7.0
    return {
        "foreground": hex_fg,
        "background": hex_bg,
        "ratio": round(ratio, 2),
        "large_text": large_text,
        "passes_aa": ratio >= aa_min,
        "passes_aaa": ratio >= aaa_min,
        "aa_minimum": aa_min,
        "aaa_minimum": aaa_min,
    }


def check_brand_palette(colors, backgrounds=("#FFFFFF", "#000000")):
    """
    Convenience check: given a list of brand colors (hex strings), test
    each against a list of likely backgrounds (default: white and black).
    Returns a list of evaluate() results, normal and large text, for
    every foreground/background pairing.
    """
    results = []
    for fg in colors:
        for bg in backgrounds:
            if fg.upper() == bg.upper():
                continue
            results.append(evaluate(fg, bg, large_text=False))
            results.append(evaluate(fg, bg, large_text=True))
    return results


# ---------------------------------------------------------------------------
# DOCX scanner — explicit run color vs explicit shading/fill color
# ---------------------------------------------------------------------------

def scan_docx(input_path):
    """
    Best-effort: find paragraphs/runs with an explicit w:color AND an
    explicit shading fill (w:shd) on the same run or paragraph, and check
    contrast between them. Returns a list of findings; each is either a
    checked pairing (with pass/fail) or a note about text color set
    without a resolvable explicit background (can't be checked — likely
    fine, since it's probably sitting on the page's plain white/theme
    background, but flagged as "unchecked" rather than silently assumed).
    """
    from docx import Document
    from docx.oxml.ns import qn

    doc = Document(input_path)
    findings = []

    for p_idx, para in enumerate(doc.paragraphs):
        p_shd = para._p.find(qn("w:pPr") + "/" + qn("w:shd")) if para._p.find(qn("w:pPr")) is not None else None
        p_bg = p_shd.get(qn("w:fill")) if p_shd is not None else None

        for r_idx, run in enumerate(para.runs):
            color_el = run._r.find(qn("w:rPr") + "/" + qn("w:color"))
            fg = color_el.get(qn("w:val")) if color_el is not None else None
            if not fg or fg.lower() == "auto":
                continue

            shd_el = run._r.find(qn("w:rPr") + "/" + qn("w:shd"))
            run_bg = shd_el.get(qn("w:fill")) if shd_el is not None else None
            bg = run_bg or p_bg

            location = f"paragraph {p_idx + 1}, run {r_idx + 1}"
            if not bg or bg.lower() in ("auto", "none"):
                findings.append({
                    "location": location, "text": run.text[:60],
                    "foreground": f"#{fg}", "background": None,
                    "status": "unchecked_no_explicit_background",
                })
                continue

            try:
                result = evaluate(f"#{fg}", f"#{bg}")
                result["location"] = location
                result["text"] = run.text[:60]
                result["status"] = "checked"
                findings.append(result)
            except ValueError:
                findings.append({
                    "location": location, "text": run.text[:60],
                    "foreground": fg, "background": bg,
                    "status": "unparseable_color",
                })

    return findings


# ---------------------------------------------------------------------------
# PPTX scanner — explicit run color vs explicit shape fill color
# ---------------------------------------------------------------------------

def scan_pptx(input_path):
    from pptx import Presentation
    from pptx.util import Pt

    prs = Presentation(input_path)
    findings = []

    for s_idx, slide in enumerate(prs.slides):
        for shape in slide.shapes:
            if not shape.has_text_frame:
                continue

            bg = None
            try:
                if shape.fill.type is not None and shape.fill.fore_color.type is not None:
                    bg = f"#{shape.fill.fore_color.rgb}"
            except Exception:
                bg = None

            for para_idx, para in enumerate(shape.text_frame.paragraphs):
                for run_idx, run in enumerate(para.runs):
                    fg = None
                    try:
                        if run.font.color and run.font.color.type is not None:
                            fg = f"#{run.font.color.rgb}"
                    except Exception:
                        fg = None
                    if not fg or not run.text.strip():
                        continue

                    location = f"slide {s_idx + 1}, shape '{shape.name}', paragraph {para_idx + 1}"
                    if not bg:
                        findings.append({
                            "location": location, "text": run.text[:60],
                            "foreground": fg, "background": None,
                            "status": "unchecked_no_explicit_background",
                        })
                        continue

                    try:
                        result = evaluate(fg, bg)
                        result["location"] = location
                        result["text"] = run.text[:60]
                        result["status"] = "checked"
                        findings.append(result)
                    except ValueError:
                        findings.append({
                            "location": location, "text": run.text[:60],
                            "foreground": fg, "background": bg,
                            "status": "unparseable_color",
                        })

    return findings
