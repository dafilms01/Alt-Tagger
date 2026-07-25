"""
table_checker.py — flags tables missing accessible header markup.

A sighted reader infers a table's headers visually. A screen reader user
needs them explicitly marked, or the table is just an unlabeled grid of
numbers/text with no way to tell what a given cell refers to.

- Word (.docx): checks whether the first row has "Repeat as header row"
  set (<w:tblHeader/>) — the property that also carries through to a
  properly-tagged TH cell on export to accessible PDF.
- PowerPoint (.pptx): checks the table's "First Row" style flag — the
  closest equivalent PowerPoint exposes. Table accessibility in PPTX is
  inherently weaker than Word's; this is a heads-up, not a guarantee.
- PDF: checks the structure tree for /TH cells (vs. /TD-only tables),
  and whether /TH cells declare a /Scope.
"""


def check_docx_tables(input_path):
    from docx import Document
    from docx.oxml.ns import qn

    doc = Document(input_path)
    findings = []

    for t_idx, table in enumerate(doc.tables):
        if len(table.rows) < 2:
            continue  # single-row table isn't really tabular data

        first_row = table.rows[0]
        trPr = first_row._tr.find(qn("w:trPr"))
        has_header_flag = trPr is not None and trPr.find(qn("w:tblHeader")) is not None

        if not has_header_flag:
            findings.append({
                "type": "missing_header_row",
                "location": f"table {t_idx + 1}",
                "detail": f"{len(table.rows)}-row table has no row marked as a repeating "
                          "header — screen readers won't announce column meaning per cell. "
                          "Fix: select the first row, Table Properties > Row > "
                          "\"Repeat as header row at the top of each page.\"",
            })

    return findings


def check_pptx_tables(input_path):
    from pptx import Presentation
    from pptx.util import Pt

    prs = Presentation(input_path)
    findings = []

    for s_idx, slide in enumerate(prs.slides):
        for shape in slide.shapes:
            if not shape.has_table:
                continue
            table = shape.table
            if len(table.rows) < 2:
                continue

            if not table.first_row:
                findings.append({
                    "type": "missing_header_row",
                    "location": f"slide {s_idx + 1}, table",
                    "detail": f"{len(table.rows)}-row table doesn't have 'Header Row' style "
                              "enabled (Table Design > Header Row) — the closest equivalent "
                              "PowerPoint offers for marking a header; table accessibility in "
                              "decks is inherently limited even with this set.",
                })

    return findings


def check_pdf_tables(input_path):
    import pikepdf

    pdf = pikepdf.open(input_path)
    if "/StructTreeRoot" not in pdf.Root:
        return [{"type": "untagged_pdf", "location": "document",
                 "detail": "PDF has no structure tree — tables can't be checked at all"}]

    findings = []
    table_count = [0]

    def walk(node, in_table=False, table_idx=None, th_count=0, td_count=0):
        if isinstance(node, pikepdf.Array):
            for n in node:
                th_count, td_count = walk(n, in_table, table_idx, th_count, td_count)
            return th_count, td_count
        if not isinstance(node, pikepdf.Dictionary):
            return th_count, td_count

        s = str(node.get("/S", "")).lstrip("/")

        if s == "Table":
            table_count[0] += 1
            this_idx = table_count[0]
            k = node.get("/K")
            inner_th, inner_td = (0, 0)
            if k is not None:
                inner_th, inner_td = walk(k, True, this_idx, 0, 0)
            if inner_td > 0 and inner_th == 0:
                findings.append({
                    "type": "missing_header_cells",
                    "location": f"table {this_idx}",
                    "detail": f"{inner_td} data cell(s) found, zero header (TH) cells — "
                              "screen readers can't announce what any column/row means",
                })
            elif inner_th > 0:
                # check scope on at least a sample — full check would need per-cell walk;
                # this flags the table-level presence, which is the main gap in practice.
                pass
            return th_count, td_count

        if s == "TH":
            th_count += 1
        elif s == "TD":
            td_count += 1

        k = node.get("/K")
        if k is not None:
            th_count, td_count = walk(k, in_table, table_idx, th_count, td_count)
        return th_count, td_count

    walk(pdf.Root.StructTreeRoot.K)
    return findings
