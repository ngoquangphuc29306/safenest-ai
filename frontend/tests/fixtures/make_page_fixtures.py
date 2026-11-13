"""Synthetic page fixtures for the multi-page contract spike. No real data.

Regenerate (from repo root):
  PYTHON_DOTENV_DISABLED=1 <backend .venv python> -I frontend/tests/fixtures/make_page_fixtures.py
Worst-case set (NOT committed; 5 incompressible 12 MP JPEGs):
  ... make_page_fixtures.py --worst-case <empty dir>
Needs ~350 MB RAM for the 108 MP image (flat content keeps the file tiny).
"""
import os
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

OUT = Path(__file__).parent / "pages"
# stored = inverse(display transform); 6 and 8 are each other's inverse, the rest are self-inverse.
STORE = {1: None, 2: Image.FLIP_LEFT_RIGHT, 3: Image.ROTATE_180, 4: Image.FLIP_TOP_BOTTOM,
         5: Image.TRANSPOSE, 6: Image.ROTATE_90, 7: Image.TRANSVERSE, 8: Image.ROTATE_270}


def upright(w=400, h=240):
    im = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(im)
    d.text((8, 8), "TOP-LEFT", fill="black", font=ImageFont.load_default(size=40))
    return im


def flat(w, h):
    # flat bands: tiny JPEG, heavy decode
    im = Image.new("RGB", (w, h), (200, 210, 220))
    d = ImageDraw.Draw(im)
    d.rectangle((w // 10, h // 10, w // 2, h // 2), fill=(30, 60, 90))
    return im


def make_orientations():
    for n, op in STORE.items():
        im = upright()
        if op is not None:
            im = im.transpose(op)
        ex = Image.Exif()
        ex[0x0112] = n
        path = OUT / f"orientation-{n}.jpg"
        im.save(path, quality=90, exif=ex)
        chk = ImageOps.exif_transpose(Image.open(path))
        assert chk.size == (400, 240), n
        assert ImageOps.invert(chk.convert("L")).crop((0, 0, 200, 120)).getbbox(), n


def make_rest():
    im = Image.new("RGBA", (400, 240), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((8, 8), "ALPHA", fill=(0, 0, 0, 255), font=ImageFont.load_default(size=40))
    im.save(OUT / "transparent.png")
    for name, (w, h) in {"huge-6000x4000": (6000, 4000), "tiny-300x200": (300, 200),
                         "huge-8000x6000": (8000, 6000), "huge-12000x9000": (12000, 9000)}.items():
        flat(w, h).save(OUT / f"{name}.jpg", quality=85)
    for junk in ("corrupt.jpg", "fake.heic", "fake.heif"):
        (OUT / junk).write_bytes(os.urandom(2048))
    # Real JPEG cut in half: browsers may still partially decode it (checked in the browser task).
    whole = (OUT / "orientation-1.jpg").read_bytes()
    (OUT / "truncated.jpg").write_bytes(whole[: len(whole) // 2])


def worst_case(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for i in range(1, 6):
        Image.frombytes("RGB", (4000, 3000), os.urandom(4000 * 3000 * 3)).save(folder / f"noise-{i}.jpg", quality=95)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--worst-case":
        worst_case(sys.argv[2])
    else:
        OUT.mkdir(parents=True, exist_ok=True)
        make_orientations()
        make_rest()
