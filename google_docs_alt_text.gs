/**
 * google_docs_alt_text.gs
 *
 * Generates and writes alt text for images directly inside a Google Doc,
 * using Claude. This is NOT a Python script — it's Google Apps Script,
 * which runs inside your Google account and is the only way to actually
 * set image alt text in a Google Doc programmatically. Google's public
 * REST API (the one our Python tools use for PDFs) has no equivalent
 * capability — Apps Script's DocumentApp service is the only door in.
 *
 * SETUP (one time, ~5 minutes):
 *   1. Open the Google Doc you want to fix.
 *   2. Extensions > Apps Script. This opens a script editor bound to
 *      this specific doc.
 *   3. Delete whatever's in the default Code.gs file, paste in everything
 *      below, and save (Ctrl/Cmd+S). Name the project if it asks.
 *   4. In the left sidebar, click the gear icon ("Project Settings").
 *      Under "Script Properties," click "Add script property."
 *      Property: ANTHROPIC_API_KEY   Value: your key (starts with sk-ant-)
 *   5. Close the script editor and reload the Google Doc. A new menu
 *      called "Alt Text Tool" will appear next to Help/Extensions.
 *   6. The FIRST time you run anything from that menu, Google will show
 *      a permissions screen ("This app isn't verified..."). That's
 *      expected — it's your own script running under your own account,
 *      not a public one. Click Advanced > Go to (project name) > Allow.
 *
 * USAGE
 *   Alt Text Tool > Preview (no changes)   — reports what it would do
 *   Alt Text Tool > Generate Alt Text Now  — actually writes alt text
 *
 * LIMITATIONS
 *   - Only processes images in the main document body (not headers,
 *     footers, or footnotes).
 *   - "Already has alt text" = anything non-empty already in the
 *     description field. There's no filename-style placeholder problem
 *     here the way there is in Word/PowerPoint, since Docs doesn't
 *     auto-fill a default description.
 *   - This script must be installed per-document (or copy it into a
 *     shared Drive script library if you want one copy for the whole
 *     team — ask if that'd help).
 */

const MODEL = "claude-sonnet-5";

function onOpen() {
  DocumentApp.getUi()
    .createMenu("Alt Text Tool")
    .addItem("Preview (no changes)", "previewAltText")
    .addItem("Generate Alt Text Now", "generateAltText")
    .addToUi();
}

function previewAltText() {
  runOnActiveDoc_(true);
}

function generateAltText() {
  runOnActiveDoc_(false);
}

function runOnActiveDoc_(dryRun) {
  const ui = DocumentApp.getUi();
  const apiKey = PropertiesService.getScriptProperties().getProperty("ANTHROPIC_API_KEY");
  if (!apiKey) {
    ui.alert(
      "No API key configured.\n\nGo to Project Settings (gear icon) in the " +
      "Apps Script editor, add a Script Property named ANTHROPIC_API_KEY " +
      "with your key, then try again."
    );
    return;
  }

  const doc = DocumentApp.getActiveDocument();
  const body = doc.getBody();
  const images = [];
  collectInlineImages_(body, images);

  if (images.length === 0) {
    ui.alert("No images found in this document.");
    return;
  }

  let written = 0, skipped = 0, errors = 0;
  const details = [];

  images.forEach(function (image, i) {
    const existingAlt = image.getAltDescription();
    if (existingAlt && existingAlt.trim() !== "") {
      skipped++;
      details.push("Image " + (i + 1) + ": already has alt text — skipped");
      return;
    }

    if (dryRun) {
      details.push("Image " + (i + 1) + ": found, no alt text yet (preview only)");
      return;
    }

    try {
      const altText = describeImage_(image, apiKey);
      image.setAltDescription(altText);
      written++;
      details.push("Image " + (i + 1) + ": " + altText);
    } catch (e) {
      errors++;
      details.push("Image " + (i + 1) + ": ERROR — " + e.message);
    }
  });

  const summary = dryRun
    ? "Found " + images.length + " image(s). " + skipped + " already have alt text; " +
      (images.length - skipped) + " would be generated."
    : written + " alt text written, " + skipped + " already had alt text, " + errors + " errors.";

  ui.alert(summary + "\n\n" + details.join("\n"));
}

/** Recursively walk the document tree collecting every InlineImage. */
function collectInlineImages_(element, results) {
  const type = element.getType();
  if (type === DocumentApp.ElementType.INLINE_IMAGE) {
    results.push(element.asInlineImage());
    return;
  }
  if (typeof element.getNumChildren === "function") {
    const n = element.getNumChildren();
    for (let i = 0; i < n; i++) {
      collectInlineImages_(element.getChild(i), results);
    }
  }
}

/** Call Claude's API with the image, return a plain-text alt description. */
function describeImage_(inlineImage, apiKey) {
  const blob = inlineImage.getBlob();
  const base64 = Utilities.base64Encode(blob.getBytes());
  const contentType = blob.getContentType() || "image/png";

  const prompt =
    "You are writing alt text for an image embedded in a professional document, " +
    "for screen-reader users.\n\n" +
    "Write ONE alt text description for the attached image. Requirements:\n" +
    "- Plain, concrete description of what's shown — no \"image of\" preamble.\n" +
    "- If it's a chart or diagram, describe the type and the key takeaway.\n" +
    "- If it's a logo or purely decorative graphic, say so plainly.\n" +
    "- One to two sentences, under 150 characters if possible, never more than 300.\n" +
    "- No markdown, no quotation marks, plain text only.\n\n" +
    "Respond with ONLY the alt text, nothing else.";

  const payload = {
    model: MODEL,
    max_tokens: 200,
    messages: [{
      role: "user",
      content: [
        { type: "image", source: { type: "base64", media_type: contentType, data: base64 } },
        { type: "text", text: prompt }
      ]
    }]
  };

  const response = UrlFetchApp.fetch("https://api.anthropic.com/v1/messages", {
    method: "post",
    contentType: "application/json",
    headers: {
      "x-api-key": apiKey,
      "anthropic-version": "2023-06-01"
    },
    payload: JSON.stringify(payload),
    muteHttpExceptions: true
  });

  const code = response.getResponseCode();
  const json = JSON.parse(response.getContentText());

  if (code !== 200) {
    const message = (json.error && json.error.message) || response.getContentText();
    throw new Error("API error (" + code + "): " + message);
  }

  const textBlock = json.content.filter(function (b) { return b.type === "text"; })[0];
  return textBlock ? textBlock.text.trim() : "";
}

/**
 * Optional: run against a doc by ID instead of the active document —
 * useful if you want to trigger this from a script/automation rather
 * than the menu. Set dryRun=true to preview without writing.
 */
function generateAltTextForDocId(docId, dryRun) {
  const doc = DocumentApp.openById(docId);
  const body = doc.getBody();
  const apiKey = PropertiesService.getScriptProperties().getProperty("ANTHROPIC_API_KEY");
  if (!apiKey) throw new Error("No ANTHROPIC_API_KEY set in Script Properties.");

  const images = [];
  collectInlineImages_(body, images);
  const report = [];

  images.forEach(function (image, i) {
    const existingAlt = image.getAltDescription();
    if (existingAlt && existingAlt.trim() !== "") {
      report.push({ index: i, status: "skipped_has_alt", existing_alt: existingAlt });
      return;
    }
    if (dryRun) {
      report.push({ index: i, status: "dry_run_would_generate" });
      return;
    }
    try {
      const altText = describeImage_(image, apiKey);
      image.setAltDescription(altText);
      report.push({ index: i, status: "alt_text_written", new_alt: altText });
    } catch (e) {
      report.push({ index: i, status: "error", error: e.message });
    }
  });

  return report;
}
