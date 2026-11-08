"""Local, bounded file validation. No OCR, extraction, remote calls or document logs."""

import logging
import os
import subprocess
import sys
import tempfile
import warnings
from pathlib import Path

from PIL import Image
from pypdf import PdfReader, overwrite_configuration

MAX_FILE_BYTES = 20 * 1024 * 1024
COPY_CHUNK = 64 * 1024
MAX_IMAGE_PIXELS = 20_000_000
MAX_PDF_PAGES = 500
VALIDATION_TIMEOUT = 10
FORMATS = {"pdf": "application/pdf", "jpeg": "image/jpeg", "png": "image/png"}


def inspect_file(path: Path) -> str:
    """Runs in a disposable subprocess; returns a format identifier only."""
    logging.disable(logging.CRITICAL)
    with path.open("rb") as source:
        prefix = source.read(8)
    if prefix.startswith(b"%PDF-"):
        overwrite_configuration(
            zlib_maximum_output_length=32 * 1024 * 1024, page_tree_maximum_entries=2000
        )
        reader = PdfReader(path, strict=True)
        try:
            if reader.is_encrypted or not 1 <= len(reader.pages) <= MAX_PDF_PAGES:
                raise ValueError("Unsupported PDF")
            for page in reader.pages:
                _ = page.mediabox  # Validate page structure without extracting text or rendering.
        finally:
            reader.close()
        return "pdf"
    if prefix.startswith(b"\x89PNG\r\n\x1a\n") or prefix.startswith(b"\xff\xd8\xff"):
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(path) as image:
                if (
                    image.format not in {"PNG", "JPEG"}
                    or image.width * image.height > MAX_IMAGE_PIXELS
                ):
                    raise ValueError("Unsupported image")
                kind = image.format.lower()
                if getattr(image, "n_frames", 1) != 1:
                    raise ValueError("Animated files are unsupported")
                image.verify()
            with Image.open(path) as image:
                image.load()  # JPEG verify alone does not fully decode the image.
        return kind
    raise ValueError("Unsupported signature")


def validate_file(path: Path) -> tuple[str, str]:
    managed = path.parent.parent.name == "safenest-upload-workspaces"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "app.integrations.contract_files",
            str(path),
            *(["--managed"] if managed else []),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=VALIDATION_TIMEOUT,
        check=False,
        cwd=Path(__file__).resolve().parents[2],
    )
    kind = result.stdout.decode("ascii", errors="replace").strip()
    if result.returncode != 0 or kind not in FORMATS:
        raise ValueError("Invalid or unsupported file")
    return FORMATS[kind], {"pdf": "pdf", "jpeg": "jpg", "png": "png"}[kind]


if __name__ == "__main__":
    try:
        path = Path(sys.argv[1])
        if sys.argv[2:] == ["--managed"]:
            from app.workers.workspaces import child_workspace

            with child_workspace(str(path.parent)):
                tempfile.tempdir = str(path.parent)
                for variable in ("TEMP", "TMP", "TMPDIR"):
                    os.environ[variable] = str(path.parent)
                print(inspect_file(path))
        else:
            print(inspect_file(path))
    except Exception:
        raise SystemExit(1) from None
