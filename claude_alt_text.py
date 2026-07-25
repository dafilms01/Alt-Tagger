"""
claude_alt_text.py — shared Claude vision-call logic used by every format
handler (PDF, DOCX, PPTX, standalone images).
"""

import base64
import io

DEFAULT_MODEL = "claude-sonnet-5"

DECORATIVE_SENTINEL = "DECORATIVE"

ALT_TEXT_PROMPT = """You are writing alt text for an image embedded in a professional document, for screen-reader users.

Context — nearby text (may be partial or unrelated to the image itself):
---
{context}
---

First, decide: is this image PURELY decorative — a background texture, a divider line, a generic stock photo used only as visual filler with no informational content, or similar? If so, respond with exactly the single word:
DECORATIVE
and nothing else.

Otherwise, write ONE alt text description for the attached image. Requirements:
- Plain, concrete description of what's shown — no "image of" / "picture of" preamble.
- If it's a photo: describe the subject and relevant action/setting.
- If it's a chart, graph, or diagram: describe the TYPE and the key takeaway/trend, not just "a chart."
- If it's a logo: describe it plainly (e.g. "Company logo") — a logo identifying an organization is usually meaningful, not decorative, unless it's a repeated watermark.
- One to two sentences. Under 150 characters if possible, never more than 300.
- No markdown, no quotation marks, plain text only.

Respond with ONLY the alt text, or ONLY the word DECORATIVE — nothing else."""


def is_decorative(text):
    return (text or "").strip().upper() == DECORATIVE_SENTINEL


def describe_image(client, model, pil_image, context_text=""):
    """Send a PIL image + optional surrounding text to Claude, return a plain-text alt description."""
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


def looks_like_placeholder(text):
    """Heuristic: is this 'alt text' actually just a filename or default shape name,
    i.e. not a real description? Used so we don't skip images that technically have
    a non-empty descr/alt attribute but it's useless (very common default behavior
    in both Word and PowerPoint)."""
    if not text:
        return True
    t = text.strip().lower()
    if not t:
        return True
    generic_prefixes = ("picture ", "image ", "img", "graphic ", "shape ")
    if any(t.startswith(p) for p in generic_prefixes):
        return True
    for ext in (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff", ".emf", ".wmf"):
        if t.endswith(ext):
            return True
    return False
