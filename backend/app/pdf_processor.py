"""Document & PDF analysis, validation, page counting, and preview generation."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import List

from .config import PREVIEW_DIR
from .security import safe_storage_path

# PyMuPDF (fitz) and Pillow imports with safe graceful handling if missing
try:
    import fitz  # PyMuPDF
except ImportError:  # pragma: no cover
    fitz = None

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None


@dataclass
class DocumentAnalysis:
    valid: bool
    page_count: int = 0
    preview_count: int = 0
    detected_paper_size: str = "A4"
    error_message: str = ""
    warnings: List[str] = None  # type: ignore

    def __post_init__(self):
        if self.warnings is None:
            self.warnings = []


def _guess_paper_size_from_points(width_pt: float, height_pt: float) -> str:
    """Guess standard paper size from PDF point dimensions (72 pt = 1 inch)."""
    short, long_ = sorted([abs(width_pt), abs(height_pt)])
    # A3: 842 x 1191 pt
    if abs(short - 842) < 40 and abs(long_ - 1191) < 40:
        return "A3"
    # Legal: 612 x 1008 pt
    if abs(short - 612) < 25 and abs(long_ - 1008) < 35:
        return "Legal"
    # Letter: 612 x 792 pt
    if abs(short - 612) < 25 and abs(long_ - 792) < 25:
        return "Letter"
    # Default A4: 595 x 842 pt
    return "A4"


def analyze_and_preview_document(file_path: Path, job_code: str, max_previews: int = 5) -> DocumentAnalysis:
    """Validate document readability, extract page count, and render safe static PNG previews."""
    ext = file_path.suffix.lower()
    if ext == ".pdf":
        return _analyze_pdf(file_path, job_code, max_previews)
    if ext in {".png", ".jpg", ".jpeg", ".webp"}:
        return _analyze_image(file_path, job_code)
    if ext == ".txt":
        return _analyze_text(file_path, job_code)
    return DocumentAnalysis(valid=False, error_message=f"Unsupported file format: {ext}")


def _analyze_pdf(file_path: Path, job_code: str, max_previews: int) -> DocumentAnalysis:
    if fitz is None:
        return DocumentAnalysis(
            valid=False,
            error_message="PyMuPDF (fitz) is not installed on the server. Run pip install PyMuPDF.",
        )
    try:
        doc = fitz.open(str(file_path))
    except Exception as exc:
        return DocumentAnalysis(valid=False, error_message=f"Unable to open PDF (corrupted or invalid): {exc}")

    try:
        if doc.is_encrypted:
            return DocumentAnalysis(
                valid=False,
                error_message="PDF is password-protected. Please send an unlocked PDF.",
            )
        page_count = doc.page_count
        if page_count <= 0:
            return DocumentAnalysis(valid=False, error_message="PDF has 0 readable pages.")

        first_page = doc.load_page(0)
        rect = first_page.rect
        detected_size = _guess_paper_size_from_points(rect.width, rect.height)

        warnings: List[str] = []
        preview_count = 0
        for i in range(min(page_count, max_previews)):
            page = doc.load_page(i)
            # Render safe raster preview at modest DPI (prevents script execution)
            pix = page.get_pixmap(dpi=110, alpha=False)
            out_path = safe_storage_path(PREVIEW_DIR, f"{job_code}_p{i + 1}.png")
            pix.save(str(out_path))
            preview_count += 1

        # Detect if mixed page sizes exist
        if page_count > 1:
            sizes = {detected_size}
            for i in range(1, min(page_count, 20)):
                r = doc.load_page(i).rect
                sizes.add(_guess_paper_size_from_points(r.width, r.height))
            if len(sizes) > 1:
                warnings.append(f"Document contains mixed page sizes: {', '.join(sorted(sizes))}.")

        return DocumentAnalysis(
            valid=True,
            page_count=page_count,
            preview_count=preview_count,
            detected_paper_size=detected_size,
            warnings=warnings,
        )
    except Exception as exc:
        return DocumentAnalysis(valid=False, error_message=f"Failed to analyze PDF pages: {exc}")
    finally:
        doc.close()


def _analyze_image(file_path: Path, job_code: str) -> DocumentAnalysis:
    if Image is None:
        return DocumentAnalysis(valid=True, page_count=1, preview_count=0, detected_paper_size="A4")
    try:
        with Image.open(file_path) as img:
            img.verify()
        with Image.open(file_path) as img:
            rgb = img.convert("RGB")
            rgb.thumbnail((900, 1200))
            out_path = safe_storage_path(PREVIEW_DIR, f"{job_code}_p1.png")
            rgb.save(out_path, format="PNG")
        return DocumentAnalysis(valid=True, page_count=1, preview_count=1, detected_paper_size="A4")
    except Exception as exc:
        return DocumentAnalysis(valid=False, error_message=f"Corrupted or unreadable image: {exc}")


def _analyze_text(file_path: Path, job_code: str) -> DocumentAnalysis:
    try:
        text = file_path.read_text(encoding="utf-8", errors="replace")
        if not text.strip():
            return DocumentAnalysis(valid=False, error_message="Text document is empty.")
        lines = text.splitlines()
        page_count = max(1, (len(lines) + 49) // 50)
        return DocumentAnalysis(valid=True, page_count=page_count, preview_count=0, detected_paper_size="A4")
    except Exception as exc:
        return DocumentAnalysis(valid=False, error_message=f"Unable to read text document: {exc}")
