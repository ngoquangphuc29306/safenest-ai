"""Read-only probe (Phase 0, G-PDF): runs every PDF in env PDF_COMPAT_IN through the REAL backend
upload validator, review budget and 2x render, plus structural checks with PyMuPDF/pypdf. Synthetic data only; no network.
Run with cwd = backend:
  PYTHON_DOTENV_DISABLED=1 PDF_COMPAT_IN=<dir> <venv>/python.exe -I -c "import sys; sys.path.insert(0, '.'); exec(open('../frontend/tests/compat/backend_pdf_probe.py', encoding='utf-8').read())"
A control PDF made by PyMuPDF itself (which writes a Producer) is probed first to prove the checks can fail."""
import io, os, sys, tempfile, uuid
from pathlib import Path

import fitz
from PIL import Image
from pypdf import PdfReader

sys.path.insert(0, os.getcwd())
from app.services.extractions import (DigitalPdfExtractor, DocumentExtractionError, REVIEW_MAX_OCR_PAGES,
                                      REVIEW_MAX_PAGE_PIXELS, RENDER_SCALE)
from app.integrations.contract_files import validate_file, inspect_file

print("limits:", REVIEW_MAX_OCR_PAGES, "pages;", REVIEW_MAX_PAGE_PIXELS, "px/page; scale", RENDER_SCALE, "; PyMuPDF", fitz.VersionBind)
FORBIDDEN = ("OpenAction", "AA", "Names", "AcroForm", "JavaScript", "Metadata", "Outlines")
extractor = DigitalPdfExtractor(40)


def structure(path):
    """Returns (list of problems, summary) using PyMuPDF; never raw byte matching."""
    bad = []
    with fitz.open(path) as doc:
        if doc.is_encrypted: bad.append("encrypted")
        if doc.embfile_count(): bad.append("embedded files")
        if doc.is_form_pdf: bad.append("form")
        if any(v for v in doc.metadata.values() if v and v != "PDF 1.7" and not str(v).startswith("PDF ")):
            bad.append(f"metadata {({k: v for k, v in doc.metadata.items() if v})}")
        cat = doc.pdf_catalog()
        for key in FORBIDDEN:
            if doc.xref_get_key(cat, key)[0] != "null": bad.append(f"catalog/{key}")
        rects, imgs = [], []
        for i, page in enumerate(doc, 1):
            if page.rotation != 0: bad.append(f"p{i} rotation {page.rotation}")
            if len(page.get_images()) != 1: bad.append(f"p{i} images={len(page.get_images())}")
            if page.get_text() != "": bad.append(f"p{i} has text")
            rects.append((page.rect.width, page.rect.height))
            im = page.get_images(full=True)
            imgs.append((im[0][2], im[0][3], im[0][8]) if im else None)  # w, h, filter
            if im and im[0][8] != "DCTDecode": bad.append(f"p{i} filter {im[0][8]}")
        pages = doc.page_count
    r = PdfReader(path, strict=True)
    if r.metadata: bad.append(f"pypdf Info dict {dict(r.metadata)}")
    return bad, pages, rects, imgs


def probe(pdf, work):
    size = pdf.stat().st_size
    try:
        validate_file(pdf); valid = "ACCEPT"
    except Exception:
        try: inspect_file(pdf); valid = "REJECT(validate_file)"
        except Exception as exc: valid = f"REJECT {type(exc).__name__}: {exc}"
    bad, pages, rects, imgs = structure(pdf)
    route = "embedded-text" if extractor.extract(uuid.uuid4(), pdf) is not None else "OCR"
    try:
        out = work / "out"; out.mkdir(exist_ok=True)
        rendered = extractor.render_pages(pdf, out)
        dims = [Image.open(p).size for p in rendered]
        budget = "ACCEPT"
        ok_dims = all(abs(d[0] - im[0]) <= 1 and abs(d[1] - im[1]) <= 1 for d, im in zip(dims, imgs))
        rect_ok = all(abs(w * 2 - im[0]) <= 1 and abs(h * 2 - im[1]) <= 1 for (w, h), im in zip(rects, imgs))
        detail = f"render={dims[0]}{'' if len(dims) == 1 else f'x{len(dims)}'} img={imgs[0][:2]} render==img±1:{ok_dims} rect*2==img:{rect_ok}"
    except DocumentExtractionError as exc:
        budget = f"REJECT({exc})"
        detail = f"rect={tuple(round(x, 1) for x in rects[0])} pages={pages} px={rects[0][0] * 2 * rects[0][1] * 2:.0f}"
    print(f"| {pdf.name} | {size / 1048576:.2f} MiB | {pages} | {valid} | {route} | {budget} | {detail} | {'OK' if not bad else 'PROBLEMS: ' + '; '.join(bad)} |")


print("| file | size | pages | validate_file (pypdf strict) | route | review budget | detail | structure |")
print("|---|---|---|---|---|---|---|---|")
with tempfile.TemporaryDirectory() as tmp:
    work = Path(tmp)
    ctl = work / "CONTROL_pymupdf.pdf"
    d = fitz.open(); pg = d.new_page(width=595, height=842)
    buf = io.BytesIO(); Image.new("RGB", (600, 800), "white").save(buf, "JPEG"); pg.insert_image(pg.rect, stream=buf.getvalue())
    d.set_metadata({"producer": "PyMuPDF", "title": "x"}); d.save(ctl); d.close()
    probe(ctl, work)
    for pdf in sorted(Path(os.environ["PDF_COMPAT_IN"]).glob("*.pdf")):
        probe(pdf, work)
