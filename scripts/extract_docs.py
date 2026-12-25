#!/usr/bin/env python3
"""Extract and clean local documents (PDF, DOCX, DOC, XLSX, PNG/JPG/WEBP, MD, TXT, HTML) into Markdown.

PDF: layout-aware Markdown via pymupdf4llm (headings, reading order, tables); optional structured
tables via pdfplumber (--pdf-mode tables / --pdf-tables force). Fallback: pymupdf4llm -> fitz -> pdftotext.
XLSX: sheet-wise Markdown tables via openpyxl (data_only) with stdlib zipfile+ElementTree fallback.
Images (.png/.jpg/.jpeg/.webp): OCR via tesseract CLI (rus+eng when available).
"""

import sys
from pathlib import Path as _Path


def _bootstrap_go_venv():
    venv_root = _Path(__file__).resolve().parents[1] / ".venv"
    if not venv_root.exists():
        return
    for site in (venv_root / "lib").glob("python*/site-packages"):
        site_s = str(site)
        if site_s not in sys.path:
            sys.path.insert(0, site_s)


_bootstrap_go_venv()

import argparse
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from http_fetch import read_text_smart

DOC_EXTS = {".pdf", ".docx", ".doc", ".xlsx", ".png", ".jpg", ".jpeg", ".webp", ".md", ".markdown", ".txt", ".rst", ".html", ".htm"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}


def clean_plain_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\u00a0", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


PDF_MODES = ("layout", "tables", "fast")
PDF_TABLES_MODES = ("auto", "force", "off")


def _clean_fitz_page_text(text: str) -> str:
    text = re.sub(r"-\n(\w+)", r"\1", text)
    lines = [l.strip() for l in text.splitlines() if not re.fullmatch(r"\d{1,4}", l.strip())]
    return "\n".join(lines)


def _pdf_via_fitz(pdf_path: str) -> str:
    """Original lightweight page-by-page PyMuPDF text extraction."""
    import fitz  # PyMuPDF

    doc = fitz.open(pdf_path)
    try:
        pages_text = [_clean_fitz_page_text(page.get_text("text")) for page in doc]
    finally:
        doc.close()
    return "\n\n".join(pages_text)


def _pdf_via_pdftotext(pdf_path: str) -> str:
    exe = shutil.which("pdftotext")
    if not exe:
        raise RuntimeError(
            "No PDF parser available: neither PyMuPDF (fitz) nor pdftotext is installed. "
            "Install PyMuPDF via pip install pymupdf or convert the PDF to .txt/.md first."
        )
    proc = subprocess.run([exe, "-layout", str(pdf_path), "-"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if proc.returncode != 0 and not proc.stdout:
        raise RuntimeError(f"pdftotext failed for {pdf_path}: {proc.stderr.decode('utf-8', 'ignore').strip()}")
    text = proc.stdout.decode("utf-8", "ignore")
    pages = [_clean_fitz_page_text(p) for p in text.split("\f")]
    return "\n\n".join(p for p in pages if p.strip())


def _pdf_via_fitz_or_pdftotext(pdf_path: str) -> tuple[str, str]:
    try:
        return _pdf_via_fitz(pdf_path), "fitz"
    except ImportError:
        return _pdf_via_pdftotext(pdf_path), "pdftotext"
    except Exception:
        if shutil.which("pdftotext"):
            return _pdf_via_pdftotext(pdf_path), "pdftotext"
        raise


def _tidy_layout_markdown(md: str) -> str:
    """Light cleanup of pymupdf4llm output: picture-text markers, <br> inside table rows."""
    out = []
    for line in md.replace("\r\n", "\n").split("\n"):
        s = line.strip()
        if s in ("<!-- Start of picture text -->", "<!-- End of picture text -->"):
            continue
        if "<br>" in line:
            line = re.sub(r"\s*<br>\s*", " " if s.startswith("|") else " / ", line)
        out.append(line.rstrip())
    return clean_plain_text("\n".join(out))


def _pdf_via_pymupdf4llm(pdf_path: str) -> str | None:
    try:
        import contextlib
        import io
    except Exception:
        return None
    try:
        # pymupdf4llm prints parser warnings (e.g. missing RapidOCR) to stdout on import; keep CLI stdout clean.
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            import pymupdf4llm
    except Exception:
        return None
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            try:
                md = pymupdf4llm.to_markdown(str(pdf_path), write_images=False, show_progress=False)
            except TypeError:
                md = pymupdf4llm.to_markdown(str(pdf_path), write_images=False)
    except Exception:
        return None
    if not md or not md.strip():
        return None
    return _tidy_layout_markdown(md)


def _has_md_pipe_tables(md: str) -> bool:
    lines = md.splitlines()
    for i, line in enumerate(lines[:-1]):
        if line.lstrip().startswith("|") and re.fullmatch(r"\s*\|[\s:|-]*-[\s:|-]*\|?\s*", lines[i + 1]):
            return True
    return False


def _norm_cell(cell) -> str:
    if cell is None:
        return ""
    s = str(cell).replace("\r", "\n").replace("\u00a0", " ")
    s = re.sub(r"-\n(?=\w)", "", s)  # de-hyphenate line breaks
    s = re.sub(r"\s*\n\s*", " ", s)  # multi-line cell breaks -> single space
    s = re.sub(r"[ \t]+", " ", s).strip()
    return s.replace("|", "\\|")


def _table_to_gfm(rows: list) -> str | None:
    """Convert a pdfplumber table (list of rows) into a clean GFM Markdown table."""
    grid = [[_norm_cell(c) for c in (row or [])] for row in rows or []]
    grid = [r for r in grid if any(r)]
    if len(grid) < 2:
        return None
    width = max(len(r) for r in grid)
    grid = [r + [""] * (width - len(r)) for r in grid]
    keep = [j for j in range(width) if any(r[j] for r in grid)]  # drop fully empty columns
    grid = [[r[j] for j in keep] for r in grid]
    if len(keep) < 2:
        return None
    multi = [r for r in grid if sum(1 for c in r if c) >= 2]
    if len(multi) < 2 or len(multi) < 0.4 * len(grid):
        return None  # layout box / prose framed by lines, not a real data table
    # Header = first row with >= 2 filled cells; preceding banner rows become a caption.
    h = next(i for i, r in enumerate(grid) if sum(1 for c in r if c) >= 2)
    captions = [" ".join(c for c in r if c) for r in grid[:h] if any(r)]
    header = [c if c else f"Col{j + 1}" for j, c in enumerate(grid[h])]
    body = []
    for r in grid[h + 1 :]:
        filled = [c for c in r if c]
        if len(filled) == 1 and len(r) > 2:  # section/group row -> bold label in first column
            r = ["**" + filled[0].strip("*") + "**"] + [""] * (len(r) - 1)
        body.append(r)
    lines = []
    if captions:
        lines.append("*" + " / ".join(captions).replace("*", "") + "*")
        lines.append("")
    lines.append("| " + " | ".join(header) + " |")
    lines.append("| " + " | ".join(["---"] * len(header)) + " |")
    for r in body:
        lines.append("| " + " | ".join(r) + " |")
    return "\n".join(lines)


def _pdfplumber_tables_md(pdf_path: str) -> list[tuple[int, str]]:
    """Return [(page_no, gfm_table_md)] found by pdfplumber; [] if pdfplumber is unavailable."""
    try:
        import contextlib
        import io
        import statistics

        import pdfplumber
    except Exception:
        return []
    found: list[tuple[int, str]] = []
    try:
        with contextlib.redirect_stderr(io.StringIO()), pdfplumber.open(str(pdf_path)) as pdf:
            for pno, page in enumerate(pdf.pages, start=1):
                try:
                    sizes = [c.get("size", 0) for c in page.chars if c.get("size")]
                    med = statistics.median(sizes) if sizes else 10.0
                    # Scale line grouping to font size: tiny-font pages otherwise merge
                    # adjacent lines and interleave characters inside cells.
                    settings = {
                        "text_y_tolerance": max(0.5, min(3.0, med * 0.4)),
                        "text_x_tolerance": max(0.5, min(3.0, med * 0.3)),
                    }
                    tables = page.extract_tables(table_settings=settings)
                except Exception:
                    continue
                seen = set()
                for t in tables or []:
                    gfm = _table_to_gfm(t)
                    if gfm and gfm not in seen:
                        seen.add(gfm)
                        found.append((pno, gfm))
                try:
                    page.flush_cache()
                except Exception:
                    pass
    except Exception:
        return found
    return found


def _ocr_scanned_pdf(pdf_path: str, ocr_lang: str | None = None, max_ocr_pages: int = 30) -> str:
    """Fallback OCR via pdftoppm + tesseract for scanned PDFs with near-empty text layer."""
    pdftoppm = shutil.which("pdftoppm")
    tesseract = shutil.which("tesseract")
    if not pdftoppm or not tesseract:
        return ""
    with tempfile.TemporaryDirectory(prefix="rag_pdf_ocr_") as tmp_dir:
        prefix = str(Path(tmp_dir) / "page")
        proc = subprocess.run(
            [pdftoppm, "-r", "200", "-l", str(max_ocr_pages), "-png", str(pdf_path), prefix],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        if proc.returncode != 0:
            return ""
        imgs = sorted(Path(tmp_dir).glob("page-*.png"))
        if not imgs:
            return ""
        parts: list[str] = []
        for idx, img in enumerate(imgs, 1):
            try:
                ocr_res = extract_clean_image(str(img), ocr_lang=ocr_lang)
                txt = ocr_res.get("content", "").strip()
                if txt:
                    parts.append(f"## Page {idx} (OCR)\n\n{txt}")
            except Exception:
                continue
        return clean_plain_text("\n\n".join(parts))


def extract_pdf_to_md(
    pdf_path: str,
    pdf_mode: str = "layout",
    pdf_tables: str = "auto",
    return_engine: bool = False,
    ocr_lang: str | None = None,
):
    """Extract a PDF to Markdown.

    pdf_mode: 'layout' (default; pymupdf4llm -> fitz -> pdftotext),
              'tables' (layout + pdfplumber GFM tables appended),
              'fast'   (original lightweight fitz page-by-page text).
    pdf_tables: 'auto' (default: in layout mode append pdfplumber tables ONLY when
                pymupdf4llm did not already extract Markdown pipe tables),
                'force' (always append), 'off' (never append).
    Falls back to tesseract OCR automatically when extracted text is near-empty (<60 non-space chars).
    """
    pdf_mode = (pdf_mode or "layout").lower()
    pdf_tables = (pdf_tables or "auto").lower()
    if pdf_mode not in PDF_MODES:
        raise ValueError(f"Unknown pdf_mode '{pdf_mode}', expected one of {PDF_MODES}")
    if pdf_tables not in PDF_TABLES_MODES:
        raise ValueError(f"Unknown pdf_tables '{pdf_tables}', expected one of {PDF_TABLES_MODES}")

    if pdf_mode == "fast":
        content, engine = _pdf_via_fitz_or_pdftotext(pdf_path)
        content = clean_plain_text(content)
    else:
        content = _pdf_via_pymupdf4llm(pdf_path)
        engine = "pymupdf4llm"
        if content is None:
            content, engine = _pdf_via_fitz_or_pdftotext(pdf_path)
            content = clean_plain_text(content)

    # Scanned PDF OCR fallback when text layer is near-empty
    if len(re.sub(r"\s+", "", content or "")) < 60:
        ocr_text = _ocr_scanned_pdf(pdf_path, ocr_lang=ocr_lang)
        if len(re.sub(r"\s+", "", ocr_text)) > len(re.sub(r"\s+", "", content or "")):
            content = ocr_text
            engine += "+tesseract_ocr"

    probe = False
    append_always = False
    if pdf_tables == "force":
        probe = append_always = True
    elif pdf_mode == "tables" and pdf_tables != "off":
        probe = append_always = True
    elif pdf_mode == "layout" and pdf_tables == "auto":
        probe = True
        append_always = False
    if probe and (append_always or not _has_md_pipe_tables(content)):
        tables = _pdfplumber_tables_md(pdf_path)
        if tables:
            parts = [content.rstrip(), "", "## Tables (pdfplumber)", ""]
            for pno, gfm in tables:
                parts.extend([f"### Page {pno}", "", gfm, ""])
            content = clean_plain_text("\n".join(parts))
            engine += "+pdfplumber"
    return (content, engine) if return_engine else content


def extract_clean_pdf(
    pdf_path: str,
    pdf_mode: str = "layout",
    pdf_tables: str = "auto",
    ocr_lang: str | None = None,
) -> dict:
    content = extract_pdf_to_md(pdf_path, pdf_mode=pdf_mode, pdf_tables=pdf_tables, ocr_lang=ocr_lang)
    return {"source": pdf_path, "type": "pdf", "content": content}


def extract_clean_docx(docx_path: str) -> dict:
    """Extract headings, paragraphs, list items, and tables from .docx using stdlib only."""
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    lines: list[str] = []
    with zipfile.ZipFile(docx_path) as zf:
        xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    body = root.find("w:body", ns)
    if body is None:
        return {"source": docx_path, "type": "docx", "content": ""}

    for child in body:
        tag = child.tag.split("}")[-1]
        if tag == "p":
            style_el = child.find("./w:pPr/w:pStyle", ns)
            style_val = style_el.attrib.get(f"{{{ns['w']}}}val", "") if style_el is not None else ""
            texts = [t.text for t in child.findall(".//w:t", ns) if t.text]
            p_text = "".join(texts).strip()
            if not p_text:
                continue
            sv_low = style_val.lower()
            if "heading1" in sv_low or style_val == "1" or sv_low in ("title", "\u0437\u0430\u0433\u043e\u043b\u043e\u0432\u043e\u043a1", "\u0437\u0430\u0433\u043e\u043b\u043e\u0432\u043e\u043a 1"):
                lines.append(f"\n# {p_text}\n")
            elif "heading2" in sv_low or style_val == "2" or sv_low in ("subtitle", "\u0437\u0430\u0433\u043e\u043b\u043e\u0432\u043e\u043a2", "\u0437\u0430\u0433\u043e\u043b\u043e\u0432\u043e\u043a 2"):
                lines.append(f"\n## {p_text}\n")
            elif "heading3" in sv_low or style_val == "3" or sv_low in ("\u0437\u0430\u0433\u043e\u043b\u043e\u0432\u043e\u043a3", "\u0437\u0430\u0433\u043e\u043b\u043e\u0432\u043e\u043a 3"):
                lines.append(f"\n### {p_text}\n")
            elif "heading4" in sv_low or style_val == "4" or sv_low in ("\u0437\u0430\u0433\u043e\u043b\u043e\u0432\u043e\u043a4", "\u0437\u0430\u0433\u043e\u043b\u043e\u0432\u043e\u043a 4"):
                lines.append(f"\n#### {p_text}\n")
            elif child.find("./w:pPr/w:numPr", ns) is not None:
                lines.append(f"- {p_text}")
            else:
                lines.append(p_text)
        elif tag == "tbl":
            rows = []
            for tr in child.findall("./w:tr", ns):
                cells = []
                for tc in tr.findall("./w:tc", ns):
                    c_texts = [t.text for t in tc.findall(".//w:t", ns) if t.text]
                    cells.append(re.sub(r"\s+", " ", "".join(c_texts)).strip().replace("|", "\\|"))
                if any(cells):
                    rows.append("| " + " | ".join(cells) + " |")
            if rows:
                lines.append("\n" + rows[0])
                cols = rows[0].count("|") - 1
                if cols > 0:
                    lines.append("| " + " | ".join(["---"] * cols) + " |")
                lines.extend(rows[1:])
                lines.append("")

    return {"source": docx_path, "type": "docx", "content": clean_plain_text("\n".join(lines))}


def find_libreoffice() -> str | None:
    return shutil.which("soffice") or shutil.which("libreoffice")


def convert_doc_to_docx(doc_path: str, out_dir: str) -> str:
    """Convert legacy .doc to .docx via LibreOffice headless mode."""
    lo_bin = find_libreoffice()
    if not lo_bin:
        raise RuntimeError(
            "LibreOffice (soffice/libreoffice) is not installed on this machine, so legacy .doc "
            f"files cannot be converted automatically: {doc_path}. "
            "Convert the file to .docx or .pdf first, or install LibreOffice."
        )
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [lo_bin, "--headless", "--convert-to", "docx", "--outdir", out_dir, doc_path],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    out_docx = Path(out_dir) / (Path(doc_path).stem + ".docx")
    if not out_docx.exists():
        raise RuntimeError(f"LibreOffice conversion did not produce expected file: {out_docx}")
    return str(out_docx)


def extract_clean_doc(doc_path: str) -> dict:
    """Extract legacy .doc by converting to .docx in a temp directory."""
    with tempfile.TemporaryDirectory(prefix="rag_doc_conv_") as tmp_dir:
        docx_path = convert_doc_to_docx(doc_path, tmp_dir)
        res = extract_clean_docx(docx_path)
    return {"source": doc_path, "type": "doc", "content": res["content"]}



def _xlsx_escape_cell(value) -> str:
    if value is None:
        return ""
    s = str(value).replace("\r\n", "\n").replace("\r", "\n")
    s = s.replace("\n", " / ").replace("|", "\\|")
    return re.sub(r"[ \t]+", " ", s).strip()


def _xlsx_trim_grid(grid: list[list[str]]) -> list[list[str]]:
    """Drop trailing empty rows/columns; keep leading structure intact."""
    while grid and all(not c for c in grid[-1]):
        grid.pop()
    if not grid:
        return []
    max_col = 0
    for row in grid:
        for i in range(len(row) - 1, -1, -1):
            if row[i]:
                max_col = max(max_col, i + 1)
                break
    if max_col == 0:
        return []
    return [row[:max_col] + [""] * (max_col - len(row[:max_col])) for row in grid]


def _xlsx_rows_to_markdown(rows: list[list[str]], sheet_name: str) -> str:
    grid = _xlsx_trim_grid([[_xlsx_escape_cell(c) for c in row] for row in rows])
    if not grid:
        return ""
    # Heuristic: single-column or 2-col key/value notes -> bullet/structured lines
    ncols = max(len(r) for r in grid)
    non_empty_cols = sum(1 for ci in range(ncols) if any((r[ci] if ci < len(r) else "") for r in grid))
    if non_empty_cols <= 1:
        lines = [f"## {sheet_name}", ""]
        for r in grid:
            cell = next((c for c in r if c), "")
            if cell:
                lines.append(f"- {cell}")
        return "\n".join(lines).rstrip()
    if non_empty_cols == 2 and all(sum(1 for c in r if c) <= 2 for r in grid):
        lines = [f"## {sheet_name}", ""]
        for r in grid:
            vals = [c for c in r if c]
            if len(vals) == 2:
                lines.append(f"- **{vals[0]}:** {vals[1]}")
            elif len(vals) == 1:
                lines.append(f"- {vals[0]}")
        return "\n".join(lines).rstrip()

    # Pad rows
    width = max(len(r) for r in grid)
    grid = [r + [""] * (width - len(r)) for r in grid]
    header = grid[0]
    body = grid[1:] if len(grid) > 1 else []
    # If header is empty-ish, synthesize Col1..N
    if not any(header):
        header = [f"Col{i+1}" for i in range(width)]
        body = grid
    lines = [
        f"## {sheet_name}",
        "",
        "| " + " | ".join(header) + " |",
        "| " + " | ".join(["---"] * width) + " |",
    ]
    for r in body:
        if any(r):
            lines.append("| " + " | ".join(r) + " |")
    return "\n".join(lines).rstrip()


def _xlsx_via_openpyxl(xlsx_path: str) -> list[tuple[str, list[list[object]]]]:
    import openpyxl

    wb_val = openpyxl.load_workbook(xlsx_path, data_only=True, read_only=True)
    wb_frm = openpyxl.load_workbook(xlsx_path, data_only=False, read_only=True)
    try:
        out: list[tuple[str, list[list[object]]]] = []
        for ws_v, ws_f in zip(wb_val.worksheets, wb_frm.worksheets):
            rows_v = [list(r) for r in ws_v.iter_rows(values_only=True)]
            rows_f = [list(r) for r in ws_f.iter_rows(values_only=True)]
            merged: list[list[object]] = []
            max_rows = max(len(rows_v), len(rows_f))
            for ri in range(max_rows):
                rv = rows_v[ri] if ri < len(rows_v) else []
                rf = rows_f[ri] if ri < len(rows_f) else []
                width = max(len(rv), len(rf))
                row_out: list[object] = []
                for ci in range(width):
                    v = rv[ci] if ci < len(rv) else None
                    f = rf[ci] if ci < len(rf) else None
                    if v is None and isinstance(f, str) and f.startswith("="):
                        row_out.append(f)
                    else:
                        row_out.append(v)
                merged.append(row_out)
            out.append((ws_v.title, merged))
        return out
    finally:
        wb_val.close()
        wb_frm.close()


def _xlsx_col_row(cell_ref: str) -> tuple[int, int]:
    m = re.match(r"^([A-Za-z]+)(\d+)$", cell_ref)
    if not m:
        return 0, 0
    col_s, row_s = m.group(1).upper(), m.group(2)
    col = 0
    for ch in col_s:
        col = col * 26 + (ord(ch) - 64)
    return col - 1, int(row_s) - 1


def _xlsx_via_stdlib(xlsx_path: str) -> list[tuple[str, list[list[object]]]]:
    """OOXML reader: workbook order, shared/inline strings, no formulas (cached values only)."""
    ns_main = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    ns_rel = {"r": "http://schemas.openxmlformats.org/package/2006/relationships"}
    ns_off = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

    with zipfile.ZipFile(xlsx_path) as zf:
        names = set(zf.namelist())
        # shared strings
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root.findall("m:si", ns_main):
                texts = [t.text or "" for t in si.findall(".//m:t", ns_main)]
                shared.append("".join(texts))

        wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
        rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        rid_to_target: dict[str, str] = {}
        for rel in rels_root.findall("r:Relationship", ns_rel):
            rid = rel.attrib.get("Id", "")
            target = rel.attrib.get("Target", "")
            if rid and target:
                rid_to_target[rid] = target

        sheets_out: list[tuple[str, list[list[object]]]] = []
        for sheet_el in wb_root.findall("m:sheets/m:sheet", ns_main):
            title = sheet_el.attrib.get("name") or "Sheet"
            rid = sheet_el.attrib.get(f"{{{ns_off}}}id") or sheet_el.attrib.get("id")
            if not rid or rid not in rid_to_target:
                continue
            target = rid_to_target[rid].lstrip("/")
            sheet_path = target if target.startswith("xl/") else f"xl/{target}"
            if sheet_path not in names:
                # sometimes Target is worksheets/sheet1.xml
                alt = "xl/" + target.lstrip("/")
                if alt in names:
                    sheet_path = alt
                else:
                    continue
            sroot = ET.fromstring(zf.read(sheet_path))
            # Build sparse grid
            cells: dict[tuple[int, int], str] = {}
            max_r, max_c = -1, -1
            for c_el in sroot.findall(".//m:sheetData/m:row/m:c", ns_main):
                ref = c_el.attrib.get("r", "")
                if not ref:
                    continue
                col_i, row_i = _xlsx_col_row(ref)
                ctype = c_el.attrib.get("t")
                v_el = c_el.find("m:v", ns_main)
                is_el = c_el.find("m:is", ns_main)
                val = ""
                if ctype == "s" and v_el is not None and v_el.text is not None:
                    try:
                        val = shared[int(v_el.text)]
                    except Exception:
                        val = v_el.text
                elif ctype == "inlineStr" and is_el is not None:
                    texts = [t.text or "" for t in is_el.findall(".//m:t", ns_main)]
                    val = "".join(texts)
                elif ctype == "b" and v_el is not None and v_el.text is not None:
                    val = "TRUE" if v_el.text == "1" else "FALSE"
                elif v_el is not None and v_el.text is not None:
                    val = v_el.text
                cells[(row_i, col_i)] = val
                max_r = max(max_r, row_i)
                max_c = max(max_c, col_i)
            if max_r < 0:
                sheets_out.append((title, []))
                continue
            grid: list[list[object]] = []
            for r in range(max_r + 1):
                row = [cells.get((r, c), "") for c in range(max_c + 1)]
                grid.append(row)
            sheets_out.append((title, grid))
        return sheets_out


def extract_clean_xlsx(xlsx_path: str) -> dict:
    """Extract each non-empty sheet as a Markdown section/table. openpyxl preferred; stdlib fallback."""
    try:
        sheets = _xlsx_via_openpyxl(xlsx_path)
        backend = "openpyxl"
    except ImportError:
        sheets = _xlsx_via_stdlib(xlsx_path)
        backend = "stdlib-ooxml"
    except Exception:
        # Corrupt/partial openpyxl read -> try stdlib
        try:
            sheets = _xlsx_via_stdlib(xlsx_path)
            backend = "stdlib-ooxml"
        except Exception:
            raise

    parts: list[str] = []
    for title, rows in sheets:
        md = _xlsx_rows_to_markdown(rows, title)
        if md.strip():
            parts.append(md)
    content = clean_plain_text("\n\n".join(parts))
    return {"source": xlsx_path, "type": "xlsx", "content": content, "backend": backend}


_TESSERACT_LANGS_CACHE: set[str] | None = None


def _tesseract_bin() -> str:
    exe = shutil.which("tesseract")
    if not exe:
        raise RuntimeError(
            "tesseract is not installed. Install tesseract-ocr and language packs "
            "(e.g. apt install tesseract-ocr tesseract-ocr-rus) to OCR images "
            "(.png/.jpg/.jpeg/.webp)."
        )
    return exe


def _tesseract_langs() -> set[str]:
    global _TESSERACT_LANGS_CACHE
    if _TESSERACT_LANGS_CACHE is not None:
        return _TESSERACT_LANGS_CACHE
    exe = _tesseract_bin()
    proc = subprocess.run(
        [exe, "--list-langs"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False
    )
    out = proc.stdout.decode("utf-8", "ignore")
    langs: set[str] = set()
    for line in out.splitlines():
        s = line.strip()
        if not s or s.lower().startswith("list of available"):
            continue
        langs.add(s)
    _TESSERACT_LANGS_CACHE = langs
    return langs


def _resolve_ocr_lang(requested: str | None = None) -> str | None:
    """Return tesseract -l value, or None to omit -l (engine default)."""
    if requested:
        return requested
    langs = _tesseract_langs()
    has_rus = "rus" in langs
    has_eng = "eng" in langs
    if has_rus and has_eng:
        return "rus+eng"
    if has_rus:
        return "rus"
    if has_eng:
        return "eng"
    return None


def extract_clean_image(image_path: str, ocr_lang: str | None = None) -> dict:
    """OCR an image via tesseract CLI (stdout). Zero extra Python dependencies."""
    exe = _tesseract_bin()
    lang = _resolve_ocr_lang(ocr_lang)
    cmd = [exe, str(image_path), "stdout", "--psm", "3"]
    if lang:
        cmd = [exe, str(image_path), "stdout", "-l", lang, "--psm", "3"]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if proc.returncode != 0 and not proc.stdout.strip():
        err = proc.stderr.decode("utf-8", "ignore").strip() or proc.stdout.decode("utf-8", "ignore").strip()
        raise RuntimeError(f"tesseract OCR failed for {image_path}: {err}")
    raw = proc.stdout.decode("utf-8", "ignore")
    content = clean_plain_text(raw)
    return {
        "source": image_path,
        "type": "image",
        "content": content,
        "ocr_lang": lang or "default",
        "backend": "tesseract",
    }

def extract_document(file_path: str, pdf_mode: str = "layout", pdf_tables: str = "auto", ocr_lang: str | None = None) -> dict:
    """Dispatch document extraction by file extension."""
    p = Path(file_path)
    ext = p.suffix.lower()
    if ext == ".pdf":
        return extract_clean_pdf(str(p), pdf_mode=pdf_mode, pdf_tables=pdf_tables, ocr_lang=ocr_lang)
    if ext == ".docx":
        return extract_clean_docx(str(p))
    if ext == ".doc":
        return extract_clean_doc(str(p))
    if ext == ".xlsx":
        return extract_clean_xlsx(str(p))
    if ext in IMAGE_EXTS:
        return extract_clean_image(str(p), ocr_lang=ocr_lang)
    if ext in (".md", ".markdown", ".txt", ".rst"):
        text, _enc = read_text_smart(p)
        return {"source": str(p), "type": ext.lstrip("."), "content": clean_plain_text(text)}
    if ext in (".html", ".htm"):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from extract_web import clean_html_to_md

        raw_html, _enc = read_text_smart(p)
        return {"source": str(p), "type": "html", "content": clean_html_to_md(raw_html)}
    raise ValueError(f"Unsupported document extension '{ext}' for: {file_path}")


def main():
    parser = argparse.ArgumentParser(description="Extract clean Markdown text from PDF/DOCX/DOC/XLSX/PNG/JPG/WEBP/MD/TXT/HTML.")
    parser.add_argument("path", help="Path to local document")
    parser.add_argument("--out", "-o", dest="out", default=None, help="Optional output .md file path")
    parser.add_argument(
        "--pdf-mode",
        choices=PDF_MODES,
        default="layout",
        help="PDF mode: layout (default, pymupdf4llm), tables (layout + pdfplumber tables), fast (plain fitz)",
    )
    parser.add_argument(
        "--pdf-tables",
        choices=PDF_TABLES_MODES,
        default="auto",
        help="pdfplumber tables: auto (default; append whenever pdfplumber detects real tables), force, off",
    )
    parser.add_argument("--engine", action="store_true", help="Print the PDF engine used to stderr")
    parser.add_argument(
        "--ocr-lang",
        default=None,
        help="Tesseract language(s) for images (default: auto rus+eng / rus / eng)",
    )
    args = parser.parse_args()
    if Path(args.path).suffix.lower() == ".pdf":
        content, engine = extract_pdf_to_md(
            args.path, pdf_mode=args.pdf_mode, pdf_tables=args.pdf_tables, return_engine=True, ocr_lang=args.ocr_lang
        )
        doc = {"source": args.path, "type": "pdf", "content": content}
        if args.engine:
            print(f"PDF_ENGINE={engine}", file=sys.stderr)
    else:
        doc = extract_document(args.path, ocr_lang=args.ocr_lang)
    if args.out:
        Path(args.out).write_text(doc["content"] + "\n", encoding="utf-8")
        print(f"WROTE {args.out} ({len(doc['content'])} chars)")
    else:
        print(doc["content"])


if __name__ == "__main__":
    main()
