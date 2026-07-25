"""
image_alt_text.py — generate alt text for a standalone image file (jpg/png/etc).

Unlike a PDF/DOCX/PPTX, a bare image has no universal "alt text slot" that
every downstream tool reads. The one real standard is the IPTC
"AltTextAccessibility" field, stored in XMP metadata — Photoshop and a
growing number of CMSs (WordPress 6.8+, some DAM systems) read it and
auto-fill alt text on upload. We write that field when exiftool is
available on the machine running this.

If exiftool isn't available, we still generate the description — it's
returned in the report for you to paste into wherever the image ends up
(a CMS, a slide, a web page's alt attribute).
"""

import io
import shutil
import subprocess
import tempfile

from PIL import Image

from claude_alt_text import describe_image, DEFAULT_MODEL

EXIFTOOL_AVAILABLE = shutil.which("exiftool") is not None


def embed_xmp_alt_text(image_path, alt_text):
    """Best-effort: write IPTC Core AltTextAccessibility via exiftool.
    Returns True if written, False if exiftool isn't available or it failed."""
    if not EXIFTOOL_AVAILABLE:
        return False
    try:
        result = subprocess.run(
            ["exiftool", "-overwrite_original",
             f"-XMP-iptcCore:AltTextAccessibility={alt_text}", image_path],
            capture_output=True, text=True, timeout=30,
        )
        return result.returncode == 0
    except Exception:
        return False


def read_existing_alt_text(image_path):
    """Best-effort: read any existing IPTC AltTextAccessibility via exiftool."""
    if not EXIFTOOL_AVAILABLE:
        return None
    try:
        result = subprocess.run(
            ["exiftool", "-s3", "-XMP-iptcCore:AltTextAccessibility", str(image_path)],
            capture_output=True, text=True, timeout=30,
        )
        value = result.stdout.strip()
        return value or None
    except Exception:
        return None


def process_image(input_path, api_key, model=DEFAULT_MODEL, dry_run=False,
                   context_text="", embed_metadata=True, force=False):
    """
    Returns (output_bytes_or_None, report_dict).
    output_bytes is the same image with XMP alt text embedded (if exiftool
    was available and embed_metadata=True), or None if not embedding/dry-run.
    """
    report = {"total_figures": 1, "figures": []}
    entry = {"index": 0}

    existing_alt = read_existing_alt_text(input_path)
    entry["existing_alt"] = existing_alt

    if existing_alt and not force:
        entry["status"] = "skipped_has_alt"
        report["figures"].append(entry)
        return None, report

    try:
        pil_image = Image.open(input_path)
        pil_image.load()
    except Exception as e:
        entry["status"] = "error_reading_image"
        entry["error"] = str(e)
        report["figures"].append(entry)
        return None, report

    entry["image_size"] = list(pil_image.size)

    if dry_run:
        entry["status"] = "dry_run_would_generate"
        report["figures"].append(entry)
        return None, report

    import anthropic
    client = anthropic.Anthropic(api_key=api_key)

    try:
        alt_text = describe_image(client, model, pil_image, context_text)
    except Exception as e:
        entry["status"] = "error_generating_alt_text"
        entry["error"] = str(e)
        report["figures"].append(entry)
        return None, report

    entry["new_alt"] = alt_text
    output_bytes = None

    if embed_metadata and EXIFTOOL_AVAILABLE:
        with tempfile.NamedTemporaryFile(suffix="_" + str(input_path).split("/")[-1]) as tmp:
            shutil.copyfile(input_path, tmp.name)
            ok = embed_xmp_alt_text(tmp.name, alt_text)
            if ok:
                with open(tmp.name, "rb") as f:
                    output_bytes = f.read()
                entry["status"] = "alt_text_written_and_embedded"
            else:
                entry["status"] = "alt_text_generated_not_embedded"
    else:
        entry["status"] = "alt_text_generated_not_embedded"
        if not EXIFTOOL_AVAILABLE:
            entry["note"] = "exiftool not installed on this machine — alt text generated but not embedded in the file"

    report["figures"].append(entry)
    return output_bytes, report
