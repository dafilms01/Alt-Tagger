# PDF Alt Text Tool

Generates and injects alt text for images in **tagged** PDFs, using Claude
to write the descriptions. Built for Buoyant's accessibility workflow,
since PDFs come from three different places (Word/Google Docs, InDesign,
and client-supplied finished PDFs) that each need a different fix.

Two ways to use it:
- **`pdf_alt_text.py`** — command line, for anyone comfortable with a terminal.
- **`streamlit_app.py`** — drag-and-drop web page, for the rest of the team.

Both share the same logic in `pdf_alt_text_core.py`.

## The core issue

A PDF is only accessible if it's **tagged** — it has an internal structure
tree marking headings, paragraphs, and figures. Alt text lives on those
figure tags. No tag structure = nowhere for alt text to attach, no matter
how good the description is. This tool fills in alt text on tags that
already exist — it can't invent tag structure for an untagged PDF.

| Source | Produces tags by default? | What to do |
|---|---|---|
| **Word / Google Docs** | Word: only if "Document structure tags for accessibility" is checked at export, or Check Accessibility is run first. Google Docs: yes, automatically. | Add alt text in the doc before export if you can (carries straight through). This tool is the safety net for anything missed. |
| **InDesign** | Only if "Create Tagged PDF" is checked on export. | Check that box, then run this tool. |
| **Client-supplied / finished PDFs** | Depends on the source. | If tagged, run the tool directly. If not, it needs full remediation (out of scope here) — flag back to the source or use Acrobat Pro. |

---

## Option A — Command line (for one person)

```bash
pip install -r requirements.txt
export ANTHROPIC_API_KEY=sk-ant-...

python pdf_alt_text.py input.pdf -o output.pdf --dry-run   # preview only
python pdf_alt_text.py input.pdf -o output.pdf             # writes alt text
python pdf_alt_text.py input.pdf -o output.pdf --force     # overwrite existing alt text too
```

Every run writes `output.pdf.report.json` alongside the PDF — skim it
before sending anything out.

---

## Option B — Web app for the whole team

`streamlit_app.py` wraps the same logic in a page with a file uploader,
progress bar, and download buttons — no command line needed.

### Run it locally first (to try it out)

```bash
pip install -r requirements.txt
export ANTHROPIC_API_KEY=sk-ant-...
streamlit run streamlit_app.py
```

Opens at `http://localhost:8501`. Anyone on the same office network can
reach it at your machine's local IP while it's running — fine for a quick
test, but it stops working the moment you close the terminal or your
laptop sleeps. For something the team can rely on, deploy it properly:

### Deploying so it's always available

**Streamlit Community Cloud (free, fastest to set up)**
1. Push this folder to a GitHub repo (can be private).
2. Go to share.streamlit.io, connect the repo, point it at `streamlit_app.py`.
3. In the app's Settings → Secrets, add:
   ```toml
   anthropic_api_key = "sk-ant-..."
   app_password = "pick-a-shared-team-password"
   ```
   The app reads these automatically — no code changes needed.
4. You get a public URL (`yourapp.streamlit.app`). **Important:** on the
   free tier that URL is reachable by anyone who has it, even with a
   private GitHub repo behind it — the `app_password` field above is what
   actually gates access. Given these PDFs include client and campaign
   material, treat the password like you would any shared credential
   (don't post it somewhere public, rotate it if someone leaves the team).

**A small private host (Render, Railway, Fly.io — a few dollars/month)**
Worth it if you want something more locked-down than a shared password —
e.g. real login, or restricting access to Buoyant's office IP / VPN.
General shape is the same on any of these:
1. Push the repo.
2. Create a new Web Service, build command `pip install -r requirements.txt`,
   start command `streamlit run streamlit_app.py --server.port $PORT --server.address 0.0.0.0`.
3. Set `ANTHROPIC_API_KEY` (and `app_password` if you want the same gate)
   as environment variables in that host's dashboard — the app already
   checks `os.environ` for the API key, so no code changes needed there either.
4. These hosts give you a private-by-default URL you control, plus real
   options for IP allowlisting or basic auth if you want to lock it down
   further.

Either path, the API key never touches the browser — it stays server-side
and the app calls Claude on the team's behalf, so nobody needs their own key.

---

## What it does under the hood

1. Opens the PDF and walks the structure tree for `/Figure` tags.
2. Traces each tag back to its actual embedded image — either a direct
   object reference, or by matching the tag's marked-content ID against
   the page's content stream.
3. Sends the image (downsized, capped at 1024px) to Claude with the
   page's visible text as context, and asks for a concise description.
4. Writes the description into the tag's `/Alt` entry and saves a new PDF.

## Current limitations

- Doesn't create tag structure for untagged PDFs (see table above).
- Doesn't descend into images nested inside Form XObjects (uncommon, but
  shows up in some InDesign/Illustrator exports) — flagged in the report
  as needing manual review.
- Doesn't decide what's decorative vs. meaningful — that call is left to
  whoever reviews the report before shipping the document.
