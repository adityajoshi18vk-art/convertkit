"""Unit tests for convertkit.core.pdf."""

from __future__ import annotations

import random
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import fitz  # PyMuPDF
import pytest
from PIL import Image
from pptx import Presentation
from pypdf import PdfReader, PdfWriter

from convertkit.config import AppConfig
from convertkit.cli import _needs_interactive_input, execute_batch_action, main as cli_main
from convertkit.core.pdf import (
    compress_pdf,
    images_to_pdf,
    merge_pdfs,
    pdf_to_docx,
    pdf_to_images,
    pdf_to_pptx,
    remove_pdf_pages,
    rotate_pdf,
    split_pdf,
)
from convertkit.core.registry import get_action
from convertkit.core.utils import (
    ConvertKitError,
    InvalidParameterError,
    UnsupportedFormatError,
    parse_page_ranges,
    unique_output_path,
)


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


@pytest.mark.parametrize("angle", [90, 180, 270])
def test_rotate_pdf_all_pages_supported_angles(tmp_path: Path, angle: int) -> None:
    src = _create_sample_pdf(tmp_path / "slides.pdf", ["Page 1", "Page 2", "Page 3"])
    original_bytes = src.read_bytes()

    res = rotate_pdf(src, angle=angle, mode="all")
    assert len(res.output_paths) == 1
    out_pdf = res.output_paths[0]
    assert out_pdf.exists()
    assert out_pdf != src
    assert out_pdf.stem == f"slides_rotated_{angle}"

    # Original PDF remains untouched.
    assert src.read_bytes() == original_bytes
    assert [page.rotation for page in PdfReader(str(src)).pages] == [0, 0, 0]

    out_reader = PdfReader(str(out_pdf))
    assert len(out_reader.pages) == 3
    assert [page.rotation for page in out_reader.pages] == [angle, angle, angle]
    assert "Page 1" in (out_reader.pages[0].extract_text() or "")
    assert "Page 2" in (out_reader.pages[1].extract_text() or "")
    assert "Page 3" in (out_reader.pages[2].extract_text() or "")


def test_rotate_pdf_single_selected_page(tmp_path: Path) -> None:
    src = _create_sample_pdf(tmp_path / "single.pdf", ["One", "Two", "Three", "Four"])

    res = rotate_pdf(src, angle=90, mode="range", page_range="2")
    out_reader = PdfReader(str(res.output_paths[0]))
    assert [page.rotation for page in out_reader.pages] == [0, 90, 0, 0]


def test_rotate_pdf_page_range_leaves_unselected_unchanged(tmp_path: Path) -> None:
    src = _create_sample_pdf(
        tmp_path / "range.pdf",
        ["P1", "P2", "P3", "P4", "P5"],
    )

    res = rotate_pdf(src, angle=180, mode="range", page_range="1-3")
    out_reader = PdfReader(str(res.output_paths[0]))
    assert [page.rotation for page in out_reader.pages] == [180, 180, 180, 0, 0]


def test_rotate_pdf_all_mode_ignores_stale_page_range(tmp_path: Path) -> None:
    src = _create_sample_pdf(tmp_path / "all.pdf", ["P1", "P2", "P3"])

    res = rotate_pdf(src, angle=90, mode="all", page_range="2")
    out_reader = PdfReader(str(res.output_paths[0]))
    assert [page.rotation for page in out_reader.pages] == [90, 90, 90]


def test_rotate_pdf_multiple_ranges_and_overlapping_dedup(tmp_path: Path) -> None:
    src = _create_sample_pdf(
        tmp_path / "multi.pdf",
        ["P1", "P2", "P3", "P4", "P5", "P6"],
    )

    res = rotate_pdf(src, angle=270, mode="range", page_range="1-3, 5")
    out_reader = PdfReader(str(res.output_paths[0]))
    assert [page.rotation for page in out_reader.pages] == [270, 270, 270, 0, 270, 0]

    # Overlapping/duplicate page specs must only rotate each page once.
    overlap_res = rotate_pdf(src, angle=90, mode="range", page_range="1-3,2,1")
    overlap_reader = PdfReader(str(overlap_res.output_paths[0]))
    assert [page.rotation for page in overlap_reader.pages] == [90, 90, 90, 0, 0, 0]


def test_rotate_pdf_accumulates_existing_rotation_and_preserves_metadata(tmp_path: Path) -> None:
    src = tmp_path / "meta.pdf"
    with fitz.open() as doc:
        doc.set_metadata({"title": "Annual Report", "author": "ConvertKit"})
        p1 = doc.new_page(width=595, height=842)
        p1.insert_text((72, 100), "Rotated Initially", fontsize=18)
        p1.set_rotation(90)
        p2 = doc.new_page(width=595, height=842)
        p2.insert_text((72, 100), "Normal Page", fontsize=18)
        doc.save(str(src))

    out_dir = tmp_path / "rotated_out"
    res = rotate_pdf(src, angle=90, mode="all", output_dir=out_dir)
    out_pdf = res.output_paths[0]
    assert out_pdf.parent == out_dir

    reader = PdfReader(str(out_pdf))
    assert [page.rotation for page in reader.pages] == [180, 90]
    assert reader.metadata is not None
    assert reader.metadata.get("/Title") == "Annual Report"
    assert reader.metadata.get("/Author") == "ConvertKit"


def test_rotate_pdf_never_overwrites_existing_output(tmp_path: Path) -> None:
    src = _create_sample_pdf(tmp_path / "doc.pdf", ["Page 1"])
    first = rotate_pdf(src, angle=90)
    second = rotate_pdf(src, angle=90)

    assert first.output_paths[0].exists()
    assert second.output_paths[0].exists()
    assert first.output_paths[0] != second.output_paths[0]
    assert second.output_paths[0].stem == "doc_rotated_90_1"


@pytest.mark.parametrize("bad_angle", [0, 45, -90, 360, 90.0, True, "90"])
def test_rotate_pdf_rejects_unsupported_angles(tmp_path: Path, bad_angle: object) -> None:
    src = _create_sample_pdf(tmp_path / "doc.pdf", ["Page 1", "Page 2"])
    with pytest.raises(InvalidParameterError):
        rotate_pdf(src, angle=bad_angle)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "bad_range",
    ["", "   ", ",", "0", "-1", "abc", "1-", "-3", "1-2-3", "4-2", "5", "1-99"],
)
def test_rotate_pdf_rejects_invalid_and_malformed_page_ranges(
    tmp_path: Path, bad_range: str
) -> None:
    src = _create_sample_pdf(tmp_path / "four.pdf", ["1", "2", "3", "4"])
    with pytest.raises(InvalidParameterError):
        rotate_pdf(src, angle=90, mode="range", page_range=bad_range)


def test_rotate_pdf_handles_empty_and_invalid_pdfs(tmp_path: Path) -> None:
    missing = tmp_path / "missing.pdf"
    with pytest.raises(FileNotFoundError):
        rotate_pdf(missing, angle=90)

    not_pdf = tmp_path / "notes.txt"
    not_pdf.write_text("hello", encoding="utf-8")
    with pytest.raises(UnsupportedFormatError):
        rotate_pdf(not_pdf, angle=90)

    corrupt_pdf = tmp_path / "corrupt.pdf"
    corrupt_pdf.write_bytes(b"not actually a valid pdf")
    with pytest.raises(ConvertKitError):
        rotate_pdf(corrupt_pdf, angle=90)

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
        rotate_pdf(zero_page_pdf, angle=90)


def test_rotate_pdf_unicode_path_and_registry_batch_execution(tmp_path: Path) -> None:
    spec = get_action("pdf-rotate")
    assert spec is not None
    assert spec.needs_dialog is True

    src = _create_sample_pdf(
        tmp_path / "दस्तावेज़ folder" / "résumé rotate.pdf",
        ["P1", "P2", "P3"],
    )
    out_dir = tmp_path / "batch_out"
    outputs, summary = execute_batch_action(
        "pdf-rotate",
        [src],
        {"angle": 180, "rotate_mode": "range", "page_range": "1,3", "output_dir": str(out_dir)},
        AppConfig(),
    )
    assert len(outputs) == 1
    assert outputs[0].exists()
    assert outputs[0].parent == out_dir
    assert "180" in summary
    assert [page.rotation for page in PdfReader(str(outputs[0])).pages] == [180, 0, 180]


def test_rotate_pdf_batch_rejects_range_before_processing(tmp_path: Path) -> None:
    first = _create_sample_pdf(tmp_path / "first.pdf", ["P1", "P2", "P3"])
    second = _create_sample_pdf(tmp_path / "second.pdf", ["P1", "P2"])
    out_dir = tmp_path / "should_not_receive_output"

    with pytest.raises(InvalidParameterError):
        execute_batch_action(
            "pdf-rotate",
            [first, second],
            {
                "angle": 90,
                "rotate_mode": "range",
                "page_range": "3",
                "output_dir": str(out_dir),
            },
            AppConfig(),
        )

    assert not out_dir.exists() or not list(out_dir.glob("*.pdf"))


def test_rotate_pdf_cli_headless_and_interactive_detection(tmp_path: Path) -> None:
    assert _needs_interactive_input("pdf-rotate", {}) is True
    assert _needs_interactive_input("pdf-rotate", {"angle": 90}) is False
    assert _needs_interactive_input(
        "pdf-rotate",
        {"angle": 90, "rotate_mode": "range"},
    ) is True

    src = _create_sample_pdf(tmp_path / "cli_doc.pdf", ["P1", "P2", "P3"])
    out_dir = tmp_path / "cli_out"
    exit_code = cli_main(
        [
            "--action",
            "pdf-rotate",
            "--angle",
            "270",
            "--pages",
            "2-3",
            "--output-dir",
            str(out_dir),
            "--no-gui",
            str(src),
        ]
    )
    assert exit_code == 0
    out_files = list(out_dir.glob("*.pdf"))
    assert len(out_files) == 1
    assert [page.rotation for page in PdfReader(str(out_files[0])).pages] == [0, 270, 270]
    assert [page.rotation for page in PdfReader(str(src)).pages] == [0, 0, 0]


def _read_page_texts(pdf_path: Path) -> list[str]:
    reader = PdfReader(str(pdf_path))
    return [(page.extract_text() or "").strip() for page in reader.pages]


def test_remove_pdf_pages_preserves_order_and_source(tmp_path: Path) -> None:
    src = _create_sample_pdf(tmp_path / "report.pdf", ["P1", "P2", "P3", "P4"])
    original_bytes = src.read_bytes()

    res = remove_pdf_pages(src, page_range="2,4")
    out_pdf = res.output_paths[0]

    assert src.read_bytes() == original_bytes
    assert out_pdf != src
    assert out_pdf.stem == "report_trimmed"
    assert _read_page_texts(out_pdf) == ["P1", "P3"]


@pytest.mark.parametrize(
    "bad_range",
    ["", "   ", ",", "1,,2", ",1", "1,", "1, ", "²", "²-3", "0", "-1", "abc",
     "1-", "-3", "1-2-3", "4-2", "5", "1-99"],
)
def test_remove_pdf_pages_rejects_malformed_ranges(tmp_path: Path, bad_range: str) -> None:
    src = _create_sample_pdf(tmp_path / "four.pdf", ["P1", "P2", "P3", "P4"])
    with pytest.raises(InvalidParameterError):
        remove_pdf_pages(src, page_range=bad_range)


@pytest.mark.parametrize("all_range", ["1-3", "1,2,3", "1-3,2"])
def test_remove_pdf_pages_rejects_deleting_all_pages(tmp_path: Path, all_range: str) -> None:
    src = _create_sample_pdf(tmp_path / "three.pdf", ["P1", "P2", "P3"])
    with pytest.raises(InvalidParameterError):
        remove_pdf_pages(src, page_range=all_range)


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


def test_remove_pdf_pages_registry_cli_and_unicode_path(tmp_path: Path) -> None:
    spec = get_action("pdf-remove-pages")
    assert spec is not None
    assert spec.needs_dialog is True

    assert _needs_interactive_input("pdf-remove-pages", {}) is True
    assert _needs_interactive_input("pdf-remove-pages", {"page_range": "2"}) is False

    src = _create_sample_pdf(
        tmp_path / "दस्तावेज़ folder" / "résumé trim.pdf",
        ["P1", "P2", "P3"],
    )
    out_dir = tmp_path / "cli_out"
    exit_code = cli_main(
        [
            "--action",
            "pdf-remove-pages",
            "--pages",
            "2",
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


def test_remove_pdf_pages_preserves_acroform_fields(tmp_path: Path) -> None:
    src = tmp_path / "form.pdf"
    with fitz.open() as doc:
        first = doc.new_page(width=300, height=300)
        first.insert_text((50, 50), "Name")
        widget = first._addWidget(fitz.PDF_WIDGET_TYPE_TEXT, "name1")
        widget.set_rect(fitz.Rect(50, 60, 200, 90))
        widget.update()
        doc.new_page(width=300, height=300)
        doc.save(str(src))

    res = remove_pdf_pages(src, page_range="2")
    out_pdf = res.output_paths[0]
    reader = PdfReader(str(out_pdf))

    fields = reader.get_fields()
    assert fields is not None
    assert "name1" in fields
    assert len(reader.pages) == 1


@pytest.mark.parametrize("bad_range", ["1,,2", ",1", "1,", "²", "²-3"])
def test_shared_page_range_parser_rejects_malformed_ranges(bad_range: str) -> None:
    with pytest.raises(InvalidParameterError):
        parse_page_ranges(bad_range, 4)


def test_remove_pdf_pages_concurrent_calls_publish_distinct_files(tmp_path: Path) -> None:
    src = _create_sample_pdf(tmp_path / "concurrent.pdf", ["P1", "P2", "P3"])
    out_dir = tmp_path / "out"

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(remove_pdf_pages, src, "2", out_dir)
            for _ in range(2)
        ]
        results = [future.result() for future in futures]

    out_paths = [result.output_paths[0] for result in results]
    assert out_paths[0] != out_paths[1]
    assert all(path.exists() for path in out_paths)


def test_remove_pdf_pages_progress_callback_failure_does_not_publish(tmp_path: Path) -> None:
    src = _create_sample_pdf(tmp_path / "callback.pdf", ["P1", "P2", "P3"])
    out_dir = tmp_path / "out"

    def fail_callback(_current: int, _total: int, _message: str) -> None:
        raise RuntimeError("callback failed")

    with pytest.raises(ConvertKitError):
        remove_pdf_pages(
            src,
            page_range="2",
            output_dir=out_dir,
            progress_cb=fail_callback,
        )

    assert not any(out_dir.glob("*.pdf"))


def test_remove_pdf_pages_batch_final_progress_failure_rolls_back(tmp_path: Path) -> None:
    src = _create_sample_pdf(tmp_path / "batch.pdf", ["P1", "P2", "P3"])
    out_dir = tmp_path / "out"

    def fail_final_callback(_current: int, _total: int, message: str) -> None:
        if message.startswith("Finished"):
            raise RuntimeError("batch callback failed")

    with pytest.raises(RuntimeError):
        execute_batch_action(
            "pdf-remove-pages",
            [src],
            {"page_range": "2", "output_dir": str(out_dir)},
            AppConfig(),
            progress_cb=fail_final_callback,
        )

    assert not any(out_dir.glob("*.pdf"))


def test_rotate_pdf_batch_prevalidation_wraps_missing_corrupt_and_encrypted(tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    missing = tmp_path / "missing.pdf"
    corrupt = tmp_path / "corrupt.pdf"
    corrupt.write_bytes(b"not a pdf")
    encrypted = tmp_path / "encrypted.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.encrypt("secret")
    with encrypted.open("wb") as fh:
        writer.write(fh)

    for bad_pdf in (missing, corrupt, encrypted):
        with pytest.raises((ConvertKitError, FileNotFoundError)) as exc_info:
            execute_batch_action(
                "pdf-rotate",
                [bad_pdf],
                {"angle": 90, "rotate_mode": "range", "page_range": "1", "output_dir": str(out_dir)},
                AppConfig(),
            )
        assert isinstance(exc_info.value, (FileNotFoundError if bad_pdf == missing else ConvertKitError))


def test_rotate_pdf_batch_rolls_back_on_mid_batch_and_final_callback_failure(tmp_path: Path) -> None:
    src = _create_sample_pdf(tmp_path / "valid.pdf", ["P1", "P2", "P3"])
    corrupt = tmp_path / "corrupt.pdf"
    corrupt.write_bytes(b"not a pdf")
    out_dir = tmp_path / "out"

    with pytest.raises(ConvertKitError):
        execute_batch_action(
            "pdf-rotate",
            [src, corrupt],
            {"angle": 90, "rotate_mode": "all", "output_dir": str(out_dir)},
            AppConfig(),
        )
    assert not any(out_dir.glob("*.pdf"))

    def fail_final(_current: int, _total: int, message: str) -> None:
        if message.startswith("Finished"):
            raise RuntimeError("rotate callback failed")

    with pytest.raises(RuntimeError):
        execute_batch_action(
            "pdf-rotate",
            [src],
            {"angle": 90, "rotate_mode": "all", "output_dir": str(out_dir)},
            AppConfig(),
            progress_cb=fail_final,
        )
    assert not any(out_dir.glob("*.pdf"))


def test_rotate_and_remove_pdf_accept_whitespace_around_dash(tmp_path: Path) -> None:
    src = _create_sample_pdf(tmp_path / "ws.pdf", ["P1", "P2", "P3", "P4"])
    out_dir = tmp_path / "out"

    rot_res = rotate_pdf(src, angle=90, mode="range", page_range="1 - 2", output_dir=out_dir)
    rot_angles = [int(p.rotation or 0) for p in PdfReader(str(rot_res.output_paths[0])).pages]
    assert rot_angles == [90, 90, 0, 0]

    rem_res = remove_pdf_pages(src, page_range="1 - 2", output_dir=out_dir)
    assert len(PdfReader(str(rem_res.output_paths[0])).pages) == 2


def test_rotate_batch_rollback_continues_after_unlink_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = _create_sample_pdf(tmp_path / "first.pdf", ["P1"])
    second = _create_sample_pdf(tmp_path / "second.pdf", ["P1"])
    out_dir = tmp_path / "out"
    blocked = out_dir / "first_rotated_90.pdf"
    callback_error = RuntimeError("batch callback failed")
    original_unlink = Path.unlink

    def unlink(path: Path, missing_ok: bool = False) -> None:
        if path == blocked:
            raise PermissionError("output is locked")
        original_unlink(path, missing_ok=missing_ok)

    def fail_final(_current: int, _total: int, message: str) -> None:
        if message.startswith("Finished"):
            raise callback_error

    monkeypatch.setattr(Path, "unlink", unlink)
    with pytest.raises(RuntimeError) as exc_info:
        execute_batch_action(
            "pdf-rotate",
            [first, second],
            {"angle": 90, "output_dir": str(out_dir)},
            AppConfig(),
            progress_cb=fail_final,
        )

    assert exc_info.value is callback_error
    assert list(out_dir.iterdir()) == [blocked]


def test_unique_output_path_skips_dangling_symlinks(tmp_path: Path) -> None:
    source = tmp_path / "sample.pdf"
    missing = tmp_path / "missing.pdf"
    try:
        (tmp_path / "sample_rotated.pdf").symlink_to(missing)
        (tmp_path / "sample_rotated_1.pdf").symlink_to(missing)
    except (NotImplementedError, PermissionError):
        pytest.skip("Creating symlinks requires platform support and permission")

    assert unique_output_path(source, suffix="_rotated") == tmp_path / "sample_rotated_2.pdf"


def test_rotate_pdf_removes_published_file_on_temp_cleanup_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _create_sample_pdf(tmp_path / "sample.pdf", ["P1"])
    out_dir = tmp_path / "out"
    cleanup_error = PermissionError("temporary file is locked")
    original_unlink = Path.unlink
    temp_unlinks = 0

    def unlink(path: Path, missing_ok: bool = False) -> None:
        nonlocal temp_unlinks
        if path.parent == out_dir and path.suffix == ".tmp":
            temp_unlinks += 1
            if temp_unlinks == 1:
                raise cleanup_error
        original_unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink)
    with pytest.raises(ConvertKitError) as exc_info:
        rotate_pdf(source, output_dir=out_dir)

    assert exc_info.value.__cause__ is cleanup_error
    assert not list(out_dir.iterdir())
