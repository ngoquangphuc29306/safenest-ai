"""Read-only probe (Phase 0 / Task 18, G-PDF): runs every PDF in env PDF_COMPAT_IN through the REAL backend
upload validator, review budget and 2x render, plus structural checks with PyMuPDF/pypdf. Synthetic data only; no network.
Run with cwd = backend:
  PYTHON_DOTENV_DISABLED=1 PDF_COMPAT_IN=<dir> <venv>/python.exe -I -c "import sys; sys.path.insert(0, '.'); exec(open('../frontend/tests/compat/backend_pdf_probe.py', encoding='utf-8').read())"
If <dir>/manifest.json exists (written by emit-sample-pdfs.test.ts) every verdict is compared with its `expect`
and the exit code is non-zero on any difference (last line: RESULT: PASS|FAIL n/m).
PDF_PROBE_MODE=self-check (or --self-check) instead builds negative-control PDFs (rotation, text, 2 images,
/OpenAction, /Names JavaScript, metadata, encryption) and requires the structural checks to flag each one.
A control PDF made by PyMuPDF itself (which writes a Producer) is probed first to prove the checks can fail."""
import io, json, os, sys, tempfile, uuid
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
    """Returns (list of problems, pages, rects, imgs) using PyMuPDF; never raw byte matching."""
    bad = []
    with fitz.open(path) as doc:
        if doc.is_encrypted: return ["encrypted"], doc.page_count, [], []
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
            imgs.append((im[0][2], im[0][3], im[0][8]) if im else None)  # w, h, filter; None = page without image
            if im and im[0][8] != "DCTDecode": bad.append(f"p{i} filter {im[0][8]}")
        pages = doc.page_count
    r = PdfReader(path, strict=True)
    if r.metadata: bad.append(f"pypdf Info dict {dict(r.metadata)}")
    return bad, pages, rects, imgs


def probe(pdf, work, declared=None):
    """Prints one table row; returns (overall verdict, structure problems)."""
    size = pdf.stat().st_size
    try:
        validate_file(pdf); valid = "ACCEPT"
    except Exception as exc_v:
        valid = f"REJECT(validate_file {type(exc_v).__name__}: {exc_v})"  # verbatim backend message
        try: inspect_file(pdf)
        except Exception as exc: valid += f" inspect: {type(exc).__name__}: {exc}"
    bad, pages, rects, imgs = structure(pdf)
    route = "embedded-text" if extractor.extract(uuid.uuid4(), pdf) is not None else "OCR"
    try:
        out = work / "out"; out.mkdir(exist_ok=True)
        rendered = extractor.render_pages(pdf, out)
        dims = [Image.open(p).size for p in rendered]
        budget = "ACCEPT"
    except DocumentExtractionError as exc:
        dims = None
        budget = f"REJECT({exc})"
    # Declared px (the Size given to buildContractPdf) vs PDF rect*2 vs backend render
    decl = (declared or {}).get("pages_px")
    dprob = dims_problems(rects, dims, decl) if decl else ["no declared size"] if declared is not None else []
    r2 = [(round(w * 2, 1), round(h * 2, 1)) for w, h in rects]
    detail = f"declared={decl and [tuple(x) for x in decl]} rect*2={r2} render={dims}"
    if valid != "ACCEPT" or bad: verdict = "REJECT:other"
    elif budget != "ACCEPT": verdict = "REJECT:budget" if "document_exceeds_review_limits" in budget else "REJECT:other"
    else: verdict = "ACCEPT"
    if dprob: verdict += " DIMS-MISMATCH"
    print(f"| {pdf.name} | {size / 1048576:.2f} MiB | {pages} | {valid} | {route} | {budget} | {detail} | {'OK' if not bad else 'PROBLEMS: ' + '; '.join(bad)} | {'; '.join(dprob) or 'OK'} |")
    return verdict, bad + dprob


def dims_problems(rects, dims, declared):
    """Per page: rect*2 == declared px (±1), and (when rendered) render == rect*2 (±1)."""
    if len(rects) != len(declared): return [f"page count {len(rects)} != declared {len(declared)}"]
    out = []
    for i, ((w, h), (dw, dh)) in enumerate(zip(rects, declared), 1):
        if abs(w * 2 - dw) > 1 or abs(h * 2 - dh) > 1: out.append(f"p{i} rect*2=({w * 2:.1f},{h * 2:.1f}) != declared ({dw},{dh})")
        if dims is not None and (abs(dims[i - 1][0] - w * 2) > 1 or abs(dims[i - 1][1] - h * 2) > 1):
            out.append(f"p{i} render={dims[i - 1]} != rect*2 ({w * 2:.1f},{h * 2:.1f})")
    return out


def _jpeg(color="white"):
    buf = io.BytesIO(); Image.new("RGB", (60, 80), color).save(buf, "JPEG"); return buf.getvalue()


def self_check(work):
    """Negative controls: each must be flagged by structure(), proving the checks can fail per category."""
    def make(name, tweak=None, **save):
        d = fitz.open(); pg = d.new_page(width=595, height=842)
        pg.insert_image(pg.rect, stream=_jpeg())
        if tweak: tweak(d, pg)
        path = work / f"NEG_{name}.pdf"; d.save(path, **save); d.close(); return path
    def catalog(key, val): return lambda d, pg: d.xref_set_key(d.pdf_catalog(), key, val)
    cases = {
        "rotation": (make("rotation", lambda d, pg: pg.set_rotation(90)), "rotation"),
        "text": (make("text", lambda d, pg: pg.insert_text((50, 50), "hello")), "has text"),
        "two-images": (make("two", lambda d, pg: pg.insert_image(fitz.Rect(0, 0, 50, 50), stream=_jpeg("black"))), "images=2"),
        "OpenAction": (make("openaction", catalog("OpenAction", "<</S/JavaScript/JS(app.alert(1))>>")), "catalog/OpenAction"),
        "JavaScript": (make("javascript", catalog("Names", "<</JavaScript<</Names[(a)<</S/JavaScript/JS(1)>>]>>>>")), "catalog/Names"),
        "metadata": (make("metadata", lambda d, pg: d.set_metadata({"title": "secret title"})), "metadata"),
        "encrypted": (make("encrypted", encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="u", owner_pw="o"), "encrypted"),
    }
    print("| negative control | verdict | structure problems |"); print("|---|---|---|")
    failed = 0
    # dims check can fail: real 595x842 pt page (rect*2 = 1190x1684) against a wrong declared size, and a correct one
    dp = make("dims")
    rects = structure(dp)[2]
    rendered = extractor.render_pages(dp, work)
    rdims = [Image.open(p).size for p in rendered]
    wrong = dims_problems(rects, rdims, [[1000, 1000]]); right = dims_problems(rects, rdims, [[1190, 1684]])
    ok = bool(wrong) and not right and bool(dims_problems(rects, [(1, 1)], [[1190, 1684]]))
    failed += not ok
    print(f"| declared-size mismatch / render != rect*2 | {'FLAGGED' if ok else 'NOT FLAGGED'} | {'; '.join(wrong)} |")
    for name, (path, needle) in cases.items():
        bad = structure(path)[0]
        hit = any(needle in b for b in bad)
        failed += not hit
        print(f"| {name} | {'FLAGGED' if hit else 'NOT FLAGGED'} | {'; '.join(bad)} |")
    print(f"SELF-CHECK: {'PASS' if not failed else 'FAIL'} {len(cases) + 1 - failed}/{len(cases) + 1}")
    return failed


with tempfile.TemporaryDirectory() as tmp:
    work = Path(tmp)
    if "--self-check" in sys.argv or os.environ.get("PDF_PROBE_MODE") == "self-check":
        sys.exit(1 if self_check(work) else 0)
    print("| file | size | pages | validate_file (pypdf strict) | route | review budget | declared px / rect*2 / render | structure | dims |")
    print("|---|---|---|---|---|---|---|---|---|")
    ctl = work / "CONTROL_pymupdf.pdf"
    d = fitz.open(); pg = d.new_page(width=595, height=842)
    pg.insert_image(pg.rect, stream=_jpeg())
    d.set_metadata({"producer": "PyMuPDF", "title": "x"}); d.save(ctl); d.close()
    probe(ctl, work)
    indir = Path(os.environ["PDF_COMPAT_IN"])
    mf = indir / "manifest.json"
    manifest = json.loads(mf.read_text(encoding="utf-8")) if mf.exists() else None
    results = {pdf.name: probe(pdf, work, (manifest or {}).get(pdf.name, None) if manifest is not None else None)[0] for pdf in sorted(indir.glob("*.pdf"))}
    if manifest is not None:
        miss = [n for n in manifest if n not in results]
        want = {"ACCEPT": "ACCEPT", "REJECT": "REJECT:budget"}  # a REJECT must be the review-budget rejection, nothing else
        diff = [f"{n}: got {results[n]}, expected {want[m['expect']]} ({m['reason']})" for n, m in manifest.items() if n in results and results[n] != want[m["expect"]]]
        for line in [f"{n}: missing PDF" for n in miss] + diff: print("MISMATCH", line)
        ok = len(manifest) - len(miss) - len(diff)
        print(f"RESULT: {'PASS' if ok == len(manifest) else 'FAIL'} {ok}/{len(manifest)}")
        sys.exit(0 if ok == len(manifest) else 1)
