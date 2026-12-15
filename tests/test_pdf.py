"""Unit tests for convertkit.core.pdf."""

from __future__ import annotations

import random
import zipfile
from pathlib import Path

import fitz  # PyMuPDF
import pytest
from PIL import Image
from pptx import Presentation
from pypdf import PdfReader

from convertkit.core.pdf import (
    compress_pdf,
    images_to_pdf,
    merge_pdfs,
    pdf_to_docx,
    pdf_to_images,
    pdf_to_pptx,
    split_pdf,
)
from convertkit.core.utils import InvalidParameterError


def _create_sample_pdf(path: Path, page_texts: list[str]) -> Path:
    """Create a multi-page PDF with distinct text on each page."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with fitz.open() as doc:
        for text in page_texts:
            page = doc.new_page(width=595, height=842)
            page.insert_text((72, 100), text, fontsize=20)
        doc.save(str(path))
    return path


def test_pdf_to_images_png_and_jpeg_respects_dpi(tmp_path: Path) -> None:
    src = _create_sample_pdf(tmp_path / "report.pdf", ["Page One", "Page Two"])

    low_res = pdf_to_images(src, image_format="png", dpi=72)
    high_res = pdf_to_images(src, image_format="jpg", dpi=150)

    assert len(low_res.output_paths) == 2
    assert len(high_res.output_paths) == 2
    assert all(p.suffix == ".png" and p.exists() for p in low_res.output_paths)
    assert all(p.suffix == ".jpg" and p.exists() for p in high_res.output_paths)

    with Image.open(low_res.output_paths[0]) as img_low, Image.open(high_res.output_paths[0]) as img_high:
        assert img_high.width > img_low.width


def test_images_to_pdf_preserves_order_and_handles_alpha(tmp_path: Path) -> None:
    p1 = tmp_path / "01_wide.png"
    p2 = tmp_path / "02_tall.png"
    p3 = tmp_path / "03_square.jpg"

    Image.new("RGBA", (400, 100), (255, 0, 0, 128)).save(p1, format="PNG")
    Image.new("RGB", (100, 400), (0, 255, 0)).save(p2, format="PNG")
    Image.new("RGB", (200, 200), (0, 0, 255)).save(p3, format="JPEG")

    res = images_to_pdf([p1, p2, p3])
    assert len(res.output_paths) == 1
    out_pdf = res.output_paths[0]
    assert out_pdf.exists()

    with fitz.open(str(out_pdf)) as doc:
        assert len(doc) == 3
        assert doc[0].rect.width > doc[0].rect.height
        assert doc[1].rect.height > doc[1].rect.width
        assert abs(doc[2].rect.width - doc[2].rect.height) < 2.0


def test_merge_pdfs_preserves_page_order(tmp_path: Path) -> None:
    pdf_a = _create_sample_pdf(tmp_path / "a.pdf", ["Alpha 1", "Alpha 2"])
    pdf_b = _create_sample_pdf(tmp_path / "b.pdf", ["Beta 3"])

    res = merge_pdfs([pdf_a, pdf_b])
    out_pdf = res.output_paths[0]
    assert out_pdf.exists()

    reader = PdfReader(str(out_pdf))
    assert len(reader.pages) == 3
    assert "Alpha 1" in (reader.pages[0].extract_text() or "")
    assert "Alpha 2" in (reader.pages[1].extract_text() or "")
    assert "Beta 3" in (reader.pages[2].extract_text() or "")


def test_split_pdf_all_and_ranges(tmp_path: Path) -> None:
    src = _create_sample_pdf(
        tmp_path / "book.pdf",
        ["Chapter 1", "Chapter 2", "Chapter 3", "Chapter 4"],
    )

    all_res = split_pdf(src, mode="all")
    assert len(all_res.output_paths) == 4

    range_combined = split_pdf(src, mode="range", page_range="1-2,4", combine_range=True)
    assert len(range_combined.output_paths) == 1
    reader = PdfReader(str(range_combined.output_paths[0]))
    assert len(reader.pages) == 3
    assert "Chapter 1" in (reader.pages[0].extract_text() or "")
    assert "Chapter 4" in (reader.pages[2].extract_text() or "")

    range_separate = split_pdf(src, mode="range", page_range="1-2,4", combine_range=False)
    assert len(range_separate.output_paths) == 2

    with pytest.raises(InvalidParameterError):
        split_pdf(src, mode="range", page_range="1-99")


def test_compress_pdf_creates_valid_output(tmp_path: Path) -> None:
    rng = random.Random(123)
    raw = bytes(rng.getrandbits(8) for _ in range(1200 * 1200 * 3))
    img_path = tmp_path / "big_img.png"
    Image.frombytes("RGB", (1200, 1200), raw).save(img_path, format="PNG")

    pdf_path = tmp_path / "heavy.pdf"
    with fitz.open() as doc:
        page = doc.new_page(width=595, height=842)
        page.insert_image(fitz.Rect(20, 20, 575, 575), filename=str(img_path))
        doc.save(str(pdf_path))

    res = compress_pdf(pdf_path, image_quality=65, max_image_dpi=120)
    out_pdf = res.output_paths[0]
    assert out_pdf.exists()
    assert out_pdf.stat().st_size < pdf_path.stat().st_size
    assert len(PdfReader(str(out_pdf)).pages) == 1


def test_pdf_to_docx_creates_valid_word_archive(tmp_path: Path) -> None:
    src = _create_sample_pdf(tmp_path / "letter.pdf", ["Hello ConvertKit Word Export"])
    res = pdf_to_docx(src)
    out_docx = res.output_paths[0]

    assert out_docx.exists()
    assert out_docx.suffix == ".docx"
    with zipfile.ZipFile(out_docx, "r") as zf:
        xml = zf.read("word/document.xml").decode("utf-8", errors="ignore")
        assert "Hello" in xml


def test_pdf_to_pptx_image_and_text_modes(tmp_path: Path) -> None:
    src = _create_sample_pdf(tmp_path / "deck.pdf", ["Slide One Title", "Slide Two Body"])

    img_res = pdf_to_pptx(src, mode="image", dpi=150)
    img_prs = Presentation(str(img_res.output_paths[0]))
    assert len(img_prs.slides) == 2
    assert len(img_prs.slides[0].shapes) == 1

    txt_res = pdf_to_pptx(src, mode="text")
    txt_prs = Presentation(str(txt_res.output_paths[0]))
    assert len(txt_prs.slides) == 2
    slide_one_text = "\n".join(
        shape.text for shape in txt_prs.slides[0].shapes if shape.has_text_frame
    )
    assert "Slide One Title" in slide_one_text


def test_pdf_unicode_and_spaces_path(tmp_path: Path) -> None:
    src = _create_sample_pdf(
        tmp_path / "दस्तावेज़ folder" / "résumé file 1.pdf",
        ["Unicode Path Check"],
    )
    res = pdf_to_images(src, image_format="png", dpi=100)
    assert len(res.output_paths) == 1
    assert res.output_paths[0].exists()
    assert res.output_paths[0].parent == src.parent
