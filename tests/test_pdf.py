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

from convertkit.cli import _needs_interactive_input, execute_batch_action, main as cli_main
from convertkit.config import AppConfig
from convertkit.core.pdf import (
    compress_pdf,
    images_to_pdf,
    merge_pdfs,
    pdf_to_docx,
    pdf_to_images,
    pdf_to_pptx,
    remove_pdf_pages,
    split_pdf,
)
from convertkit.core.registry import get_action
from convertkit.core.utils import ConvertKitError, InvalidParameterError, UnsupportedFormatError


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


def _read_page_texts(pdf_path: Path) -> list[str]:
    reader = PdfReader(str(pdf_path))
    return [(page.extract_text() or "").strip() for page in reader.pages]


def test_remove_pdf_pages_single_and_source_unchanged(tmp_path: Path) -> None:
    src = _create_sample_pdf(tmp_path / "report.pdf", ["P1", "P2", "P3", "P4"])
    original_bytes = src.read_bytes()

    res = remove_pdf_pages(src, page_range="2")
    assert len(res.output_paths) == 1
    out_pdf = res.output_paths[0]
    assert out_pdf.exists()
    assert out_pdf != src
    assert out_pdf.stem == "report_trimmed"

    assert src.read_bytes() == original_bytes
    assert _read_page_texts(src) == ["P1", "P2", "P3", "P4"]
    assert _read_page_texts(out_pdf) == ["P1", "P3", "P4"]


@pytest.mark.parametrize(
    ("page_range", "expected_texts"),
    [
        ("2,5,8", ["P1", "P3", "P4", "P6", "P7", "P9", "P10"]),
        ("2-5", ["P1", "P6", "P7", "P8", "P9", "P10"]),
        ("1-2,7-8", ["P3", "P4", "P5", "P6", "P9", "P10"]),
        ("2,4-6,9", ["P1", "P3", "P7", "P8", "P10"]),
        ("2-4,3,2", ["P1", "P5", "P6", "P7", "P8", "P9", "P10"]),
        ("9,2,4-6", ["P1", "P3", "P7", "P8", "P10"]),
    ],
)
def test_remove_pdf_pages_patterns_preserve_order(
    tmp_path: Path, page_range: str, expected_texts: list[str]
) -> None:
    src = _create_sample_pdf(
        tmp_path / "ten.pdf",
        [f"P{i}" for i in range(1, 11)],
    )

    res = remove_pdf_pages(src, page_range=page_range)
    out_pdf = res.output_paths[0]
    assert _read_page_texts(out_pdf) == expected_texts


def test_remove_pdf_pages_preserves_metadata_and_rotation(tmp_path: Path) -> None:
    src = tmp_path / "meta.pdf"
    with fitz.open() as doc:
        doc.set_metadata({"title": "Trimmed Report", "author": "ConvertKit"})
        p1 = doc.new_page(width=595, height=842)
        p1.insert_text((72, 100), "Keep Rotated", fontsize=18)
        p1.set_rotation(90)
        p2 = doc.new_page(width=595, height=842)
        p2.insert_text((72, 100), "Drop Me", fontsize=18)
        p3 = doc.new_page(width=595, height=842)
        p3.insert_text((72, 100), "Keep Upright", fontsize=18)
        doc.save(str(src))

    out_dir = tmp_path / "out"
    res = remove_pdf_pages(src, page_range="2", output_dir=out_dir)
    out_pdf = res.output_paths[0]
    assert out_pdf.parent == out_dir

    reader = PdfReader(str(out_pdf))
    assert len(reader.pages) == 2
    assert [page.rotation for page in reader.pages] == [90, 0]
    assert reader.metadata is not None
    assert reader.metadata.get("/Title") == "Trimmed Report"
    assert reader.metadata.get("/Author") == "ConvertKit"


def test_remove_pdf_pages_never_overwrites_existing_output(tmp_path: Path) -> None:
    src = _create_sample_pdf(tmp_path / "doc.pdf", ["P1", "P2", "P3"])
    first = remove_pdf_pages(src, page_range="2")
    second = remove_pdf_pages(src, page_range="2")

    assert first.output_paths[0].exists()
    assert second.output_paths[0].exists()
    assert first.output_paths[0] != second.output_paths[0]
    assert second.output_paths[0].stem == "doc_trimmed_1"


@pytest.mark.parametrize(
    "bad_range",
    [
        "",
        "   ",
        ",",
        "1,,2",
        ",1",
        "1,",
        "1, ",
        "²",
        "²-3",
        "0",
        "-1",
        "abc",
        "1-",
        "-3",
        "1-2-3",
        "4-2",
        "5",
        "1-99",
    ],
)
def test_remove_pdf_pages_rejects_invalid_and_malformed_ranges(
    tmp_path: Path, bad_range: str
) -> None:
    src = _create_sample_pdf(tmp_path / "four.pdf", ["P1", "P2", "P3", "P4"])
    with pytest.raises(InvalidParameterError):
        remove_pdf_pages(src, page_range=bad_range)


@pytest.mark.parametrize("all_range", ["1-3", "1,2,3", "1-3,2"])
def test_remove_pdf_pages_rejects_deleting_all_pages(tmp_path: Path, all_range: str) -> None:
    src = _create_sample_pdf(tmp_path / "three.pdf", ["P1", "P2", "P3"])
    with pytest.raises(InvalidParameterError):
        remove_pdf_pages(src, page_range=all_range)


def test_remove_pdf_pages_handles_empty_and_invalid_pdfs(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        remove_pdf_pages(tmp_path / "missing.pdf", page_range="1")

    not_pdf = tmp_path / "notes.txt"
    not_pdf.write_text("hello", encoding="utf-8")
    with pytest.raises(UnsupportedFormatError):
        remove_pdf_pages(not_pdf, page_range="1")

    corrupt_pdf = tmp_path / "corrupt.pdf"
    corrupt_pdf.write_bytes(b"not a valid pdf")
    with pytest.raises(ConvertKitError):
        remove_pdf_pages(corrupt_pdf, page_range="1")

    zero_page_pdf = tmp_path / "empty.pdf"
    zero_page_pdf.write_bytes(
        b"%PDF-1.4\n"
        b"1 0 obj<< /Type /Catalog /Pages 2 0 R >>endobj\n"
        b"2 0 obj<< /Type /Pages /Kids [] /Count 0 >>endobj\n"
        b"xref\n0 3\n0000000000 65535 f \n"
        b"0000000009 00000 n \n0000000058 00000 n \n"
        b"trailer<< /Size 3 /Root 1 0 R >>\nstartxref\n110\n%%EOF\n"
    )
    with pytest.raises(ConvertKitError):
        remove_pdf_pages(zero_page_pdf, page_range="1")


def test_remove_pdf_pages_registry_batch_and_unicode_path(tmp_path: Path) -> None:
    spec = get_action("pdf-remove-pages")
    assert spec is not None
    assert spec.needs_dialog is True

    src = _create_sample_pdf(
        tmp_path / "दस्तावेज़ folder" / "résumé trim.pdf",
        ["P1", "P2", "P3", "P4"],
    )
    out_dir = tmp_path / "batch_out"
    outputs, summary = execute_batch_action(
        "pdf-remove-pages",
        [src],
        {"page_range": "2,4", "output_dir": str(out_dir)},
        AppConfig(),
    )
    assert len(outputs) == 1
    assert outputs[0].exists()
    assert outputs[0].parent == out_dir
    assert "Removed 2" in summary
    assert _read_page_texts(outputs[0]) == ["P1", "P3"]


def test_remove_pdf_pages_batch_validates_every_pdf_before_writing(tmp_path: Path) -> None:
    first = _create_sample_pdf(tmp_path / "first.pdf", ["P1", "P2", "P3", "P4"])
    second = _create_sample_pdf(tmp_path / "second.pdf", ["S1", "S2"])
    out_dir = tmp_path / "batch_out"

    with pytest.raises(InvalidParameterError):
        execute_batch_action(
            "pdf-remove-pages",
            [first, second],
            {"page_range": "4", "output_dir": str(out_dir)},
            AppConfig(),
        )

    assert not out_dir.exists()
    assert not (tmp_path / "first_trimmed.pdf").exists()
    assert not (tmp_path / "second_trimmed.pdf").exists()


def test_remove_pdf_pages_cli_headless_and_interactive_detection(tmp_path: Path) -> None:
    assert _needs_interactive_input("pdf-remove-pages", {}) is True
    assert _needs_interactive_input("pdf-remove-pages", {"page_range": "2,4"}) is False

    src = _create_sample_pdf(tmp_path / "cli_doc.pdf", ["P1", "P2", "P3", "P4", "P5"])
    out_dir = tmp_path / "cli_out"
    exit_code = cli_main(
        [
            "--action",
            "pdf-remove-pages",
            "--pages",
            "2,4-5",
            "--output-dir",
            str(out_dir),
            "--no-gui",
            str(src),
        ]
    )
    assert exit_code == 0
    out_files = list(out_dir.glob("*.pdf"))
    assert len(out_files) == 1
    assert _read_page_texts(out_files[0]) == ["P1", "P3"]
    assert _read_page_texts(src) == ["P1", "P2", "P3", "P4", "P5"]
