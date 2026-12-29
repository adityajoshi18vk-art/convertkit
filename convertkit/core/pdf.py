"""Offline PDF conversion, merging, splitting, page removal, rotation, compression, and Office export."""

from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass
from io import BytesIO
import os
from pathlib import Path
import tempfile
from typing import Literal, Sequence

import fitz  # PyMuPDF
import img2pdf
from PIL import Image, ImageOps
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt
from pypdf import PdfReader, PdfWriter

from convertkit.core.images import IMAGE_EXTENSIONS, _open_image, _prepare_for_format
from convertkit.core.utils import (
    ConvertKitError,
    InvalidParameterError,
    ProgressCallback,
    UnsupportedFormatError,
    ensure_file_exists,
    format_file_size,
    normalize_ext,
    parse_page_ranges,
    unique_named_path,
    unique_output_path,
)

PDF_EXTENSIONS: tuple[str, ...] = (".pdf",)
PptxMode = Literal["image", "text"]
SplitMode = Literal["all", "range"]
RotateMode = Literal["all", "range"]

_VALID_ROTATE_ANGLES: tuple[int, ...] = (90, 180, 270)
_MAX_PPTX_INCHES = 56.0


@dataclass(frozen=True)
class PdfOperationResult:
    """Metadata returned after completing a PDF operation."""

    output_paths: list[Path]
    details: str = ""


def _ensure_pdf(path: str | Path) -> Path:
    src = ensure_file_exists(path)
    if normalize_ext(src) != ".pdf":
        raise UnsupportedFormatError(f"Expected a .pdf file, got '{src.name}'.")
    return src


def _notify(cb: ProgressCallback | None, current: int, total: int, message: str) -> None:
    if cb is not None:
        cb(current, total, message)


def pdf_to_images(
    input_path: str | Path,
    image_format: str = "png",
    dpi: int = 150,
    output_dir: Path | None = None,
    progress_cb: ProgressCallback | None = None,
) -> PdfOperationResult:
    """Render each page of a PDF to an individual PNG or JPEG image."""
    src = _ensure_pdf(input_path)
    fmt = image_format.strip().lower().lstrip(".")
    if fmt in ("jpg", "jpeg"):
        ext = ".jpg"
        pillow_fmt = "JPEG"
    elif fmt == "png":
        ext = ".png"
        pillow_fmt = "PNG"
    else:
        raise UnsupportedFormatError("PDF to images supports 'png' or 'jpeg'.")

    if not (36 <= dpi <= 600):
        raise InvalidParameterError("DPI must be between 36 and 600.")

    outputs: list[Path] = []
    scale = dpi / 72.0
    matrix = fitz.Matrix(scale, scale)

    try:
        with fitz.open(str(src)) as doc:
            total = len(doc)
            if total == 0:
                raise ConvertKitError("PDF contains no pages.")
            pad = max(3, len(str(total)))

            for index, page in enumerate(doc, start=1):
                _notify(progress_cb, index - 1, total, f"Rendering page {index}/{total}...")
                pix = page.get_pixmap(matrix=matrix, alpha=False)
                out_path = unique_output_path(
                    src,
                    suffix=f"_page_{index:0{pad}d}",
                    new_ext=ext,
                    output_dir=output_dir,
                )
                if pillow_fmt == "PNG":
                    pix.save(str(out_path))
                else:
                    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                    img.save(out_path, format="JPEG", quality=92, optimize=True)
                outputs.append(out_path)

            _notify(progress_cb, total, total, f"Rendered {total} page(s).")
    except ConvertKitError:
        raise
    except Exception as exc:
        raise ConvertKitError(f"Failed to convert PDF to images: {exc}") from exc

    return PdfOperationResult(
        output_paths=outputs,
        details=f"Exported {len(outputs)} page(s) as {pillow_fmt} at {dpi} DPI",
    )


def images_to_pdf(
    image_paths: Sequence[str | Path],
    output_dir: Path | None = None,
    output_name: str | None = None,
    progress_cb: ProgressCallback | None = None,
) -> PdfOperationResult:
    """Combine one or more images into a single PDF while preserving input order."""
    if not image_paths:
        raise InvalidParameterError("At least one image file is required.")

    validated: list[Path] = []
    for p in image_paths:
        path = ensure_file_exists(p)
        if normalize_ext(path) not in IMAGE_EXTENSIONS:
            raise UnsupportedFormatError(f"Unsupported image file: '{path.name}'.")
        validated.append(path)

    total = len(validated)
    encoded_streams: list[bytes] = []

    for idx, img_path in enumerate(validated, start=1):
        _notify(progress_cb, idx - 1, total, f"Preparing {img_path.name} ({idx}/{total})...")
        img = _open_image(img_path)
        rgb = _prepare_for_format(img, "JPEG")
        buf = BytesIO()
        if normalize_ext(img_path) in (".png", ".bmp"):
            rgb.save(buf, format="PNG", optimize=True)
        else:
            rgb.save(buf, format="JPEG", quality=92, optimize=True)
        encoded_streams.append(buf.getvalue())

    first = validated[0]
    target_dir = Path(output_dir) if output_dir is not None else first.parent
    if output_name:
        base_name = output_name if output_name.lower().endswith(".pdf") else f"{output_name}.pdf"
        out_path = unique_named_path(base_name, target_dir)
    elif len(validated) == 1:
        out_path = unique_output_path(first, suffix="", new_ext=".pdf", output_dir=output_dir)
    else:
        out_path = unique_output_path(first, suffix="_combined", new_ext=".pdf", output_dir=output_dir)

    try:
        pdf_bytes = img2pdf.convert(encoded_streams)
        if pdf_bytes is None:
            raise ConvertKitError("img2pdf produced an empty PDF.")
        out_path.write_bytes(pdf_bytes)
    except ConvertKitError:
        raise
    except Exception as exc:
        raise ConvertKitError(f"Failed to create PDF from images: {exc}") from exc

    _notify(progress_cb, total, total, f"Created {out_path.name}.")
    return PdfOperationResult(
        output_paths=[out_path],
        details=f"Combined {len(validated)} image(s) into {out_path.name}",
    )


def merge_pdfs(
    pdf_paths: Sequence[str | Path],
    output_dir: Path | None = None,
    output_name: str | None = None,
    progress_cb: ProgressCallback | None = None,
) -> PdfOperationResult:
    """Merge multiple PDF files into a single PDF in the given order."""
    if len(pdf_paths) < 2:
        raise InvalidParameterError("Select at least 2 PDF files to merge.")

    validated = [_ensure_pdf(p) for p in pdf_paths]
    total = len(validated)
    writer = PdfWriter()

    try:
        for idx, pdf_path in enumerate(validated, start=1):
            _notify(progress_cb, idx - 1, total, f"Adding {pdf_path.name} ({idx}/{total})...")
            writer.append(str(pdf_path))

        first = validated[0]
        target_dir = Path(output_dir) if output_dir is not None else first.parent
        if output_name:
            base = output_name if output_name.lower().endswith(".pdf") else f"{output_name}.pdf"
            out_path = unique_named_path(base, target_dir)
        else:
            out_path = unique_output_path(first, suffix="_merged", new_ext=".pdf", output_dir=output_dir)

        with out_path.open("wb") as fh:
            writer.write(fh)
    except ConvertKitError:
        raise
    except Exception as exc:
        raise ConvertKitError(f"Failed to merge PDFs: {exc}") from exc
    finally:
        writer.close()

    _notify(progress_cb, total, total, f"Merged {total} PDFs into {out_path.name}.")
    return PdfOperationResult(
        output_paths=[out_path],
        details=f"Merged {total} PDF files into {out_path.name}",
    )


def split_pdf(
    input_path: str | Path,
    mode: SplitMode = "all",
    page_range: str = "",
    combine_range: bool = True,
    output_dir: Path | None = None,
    progress_cb: ProgressCallback | None = None,
) -> PdfOperationResult:
    """Split a PDF into individual pages or extract specific page ranges."""
    src = _ensure_pdf(input_path)
    try:
        reader = PdfReader(str(src))
        total_pages = len(reader.pages)
        if total_pages == 0:
            raise ConvertKitError("PDF contains no pages.")

        outputs: list[Path] = []
        pad = max(3, len(str(total_pages)))

        if mode == "all":
            for idx in range(total_pages):
                _notify(progress_cb, idx, total_pages, f"Extracting page {idx + 1}/{total_pages}...")
                writer = PdfWriter()
                writer.add_page(reader.pages[idx])
                out_path = unique_output_path(
                    src,
                    suffix=f"_page_{idx + 1:0{pad}d}",
                    new_ext=".pdf",
                    output_dir=output_dir,
                )
                with out_path.open("wb") as fh:
                    writer.write(fh)
                writer.close()
                outputs.append(out_path)
            _notify(progress_cb, total_pages, total_pages, f"Split into {total_pages} files.")
            return PdfOperationResult(
                output_paths=outputs,
                details=f"Split into {len(outputs)} single-page PDF(s)",
            )

        if mode == "range":
            groups = parse_page_ranges(page_range, total_pages)
            if combine_range:
                flat_indices = [idx for grp in groups for idx in grp]
                _notify(progress_cb, 0, len(flat_indices), "Extracting selected pages...")
                writer = PdfWriter()
                for step, page_idx in enumerate(flat_indices, start=1):
                    writer.add_page(reader.pages[page_idx])
                    _notify(progress_cb, step, len(flat_indices), f"Added page {page_idx + 1}...")

                safe_tag = page_range.replace(" ", "").replace(",", "_")[:40].rstrip("_-")
                out_path = unique_output_path(
                    src,
                    suffix=f"_pages_{safe_tag or 'selected'}",
                    new_ext=".pdf",
                    output_dir=output_dir,
                )
                with out_path.open("wb") as fh:
                    writer.write(fh)
                writer.close()
                outputs.append(out_path)
            else:
                for step, grp in enumerate(groups, start=1):
                    _notify(progress_cb, step - 1, len(groups), f"Writing part {step}/{len(groups)}...")
                    writer = PdfWriter()
                    for page_idx in grp:
                        writer.add_page(reader.pages[page_idx])
                    label = (
                        f"p{grp[0] + 1}"
                        if len(grp) == 1
                        else f"p{grp[0] + 1}-{grp[-1] + 1}"
                    )
                    out_path = unique_output_path(
                        src,
                        suffix=f"_{label}",
                        new_ext=".pdf",
                        output_dir=output_dir,
                    )
                    with out_path.open("wb") as fh:
                        writer.write(fh)
                    writer.close()
                    outputs.append(out_path)
                _notify(progress_cb, len(groups), len(groups), f"Created {len(outputs)} split PDF(s).")

            return PdfOperationResult(
                output_paths=outputs,
                details=f"Extracted pages ({page_range}) into {len(outputs)} file(s)",
            )

        raise InvalidParameterError(f"Unknown split mode '{mode}'. Use 'all' or 'range'.")
    except ConvertKitError:
        raise
    except Exception as exc:
        raise ConvertKitError(f"Failed to split PDF: {exc}") from exc


def _parse_pdf_removal_ranges(spec: str, total_pages: int) -> list[list[int]]:
    """Parse strict 1-based removal ranges using the shared ASCII-only parser."""
    return parse_page_ranges((spec or "").strip(), total_pages)


def _publish_pdf_atomically(
    writer: PdfWriter,
    src: Path,
    output_dir: Path | None,
    suffix: str = "_trimmed",
) -> Path:
    """Write a complete PDF to a temporary file, then publish it with exclusive creation."""
    target_dir = Path(output_dir) if output_dir is not None else src.parent
    target_dir.mkdir(parents=True, exist_ok=True)
    candidate = unique_output_path(src, suffix=suffix, new_ext=".pdf", output_dir=target_dir)

    while True:
        temp_handle = tempfile.NamedTemporaryFile(
            mode="wb",
            prefix=".convertkit-",
            suffix=".tmp",
            dir=target_dir,
            delete=False,
        )
        temp_path = Path(temp_handle.name)
        linked = False
        try:
            with temp_handle:
                writer.write(temp_handle)
                temp_handle.flush()
                os.fsync(temp_handle.fileno())

            try:
                os.link(temp_path, candidate)
                linked = True
            except FileExistsError:
                temp_path.unlink(missing_ok=True)
                candidate = unique_output_path(
                    src,
                    suffix=suffix,
                    new_ext=".pdf",
                    output_dir=target_dir,
                )
                continue

            temp_path.unlink(missing_ok=True)
            return candidate
        except Exception:
            if linked:
                with suppress(OSError):
                    candidate.unlink(missing_ok=True)
            with suppress(OSError):
                temp_path.unlink(missing_ok=True)
            raise


def validate_pdf_page_removal(input_path: str | Path, page_range: str) -> None:
    """Validate a page-removal range against a PDF without creating an output file."""
    src = _ensure_pdf(input_path)
    try:
        with src.open("rb") as in_fh:
            reader = PdfReader(in_fh)
            total_pages = len(reader.pages)
            if total_pages == 0:
                raise ConvertKitError("PDF contains no pages.")

            groups = _parse_pdf_removal_ranges((page_range or "").strip(), total_pages)
            remove_indices = {idx for grp in groups for idx in grp}
            if len(remove_indices) >= total_pages:
                raise InvalidParameterError(
                    "Cannot remove all pages from the PDF. At least one page must remain."
                )
    except ConvertKitError:
        raise
    except Exception as exc:
        raise ConvertKitError(f"Failed to validate PDF page removal: {exc}") from exc


def remove_pdf_pages(
   input_path: str | Path,
   page_range: str,
   output_dir: Path | None = None,
   progress_cb: ProgressCallback | None = None,
) -> PdfOperationResult:
   """Remove selected 1-based pages and save the remaining pages to a new PDF."""
   validate_pdf_page_removal(input_path, page_range)
   src = _ensure_pdf(input_path)
   range_spec = (page_range or "").strip()

   writer = PdfWriter()
   try:
       with src.open("rb") as in_fh:
           reader = PdfReader(in_fh)
           total_pages = len(reader.pages)
           groups = _parse_pdf_removal_ranges(range_spec, total_pages)
           remove_indices = {idx for grp in groups for idx in grp}
           keep_indices = [idx for idx in range(total_pages) if idx not in remove_indices]

           writer.append(reader, pages=keep_indices)

           if reader.metadata:
               meta = {
                   k: str(v)
                   for k, v in reader.metadata.items()
                   if isinstance(k, str) and v is not None and k != "/Producer"
               }
               if meta:
                   writer.add_metadata(meta)

           for step, page_idx in enumerate(keep_indices, start=1):
               _notify(
                   progress_cb,
                   step - 1,
                   len(keep_indices),
                   f"Keeping page {page_idx + 1}/{total_pages}...",
               )

           out_path = _publish_pdf_atomically(writer, src, output_dir)

       try:
           _notify(
               progress_cb,
               len(keep_indices),
               len(keep_indices),
               f"Removed {len(remove_indices)} page(s); {len(keep_indices)} remaining.",
           )
       except Exception as exc:
           out_path.unlink(missing_ok=True)
           raise ConvertKitError("Failed to report PDF removal completion.") from exc
   except ConvertKitError:
       raise
   except Exception as exc:
       raise ConvertKitError(f"Failed to remove pages from PDF: {exc}") from exc
   finally:
       writer.close()

   return PdfOperationResult(
       output_paths=[out_path],
       details=f"Removed {len(remove_indices)} page(s) ({len(keep_indices)} remaining)",
   )


def validate_pdf_rotation(
    input_path: str | Path,
    angle: int = 90,
    mode: RotateMode = "all",
    page_range: str = "",
) -> None:
    """Validate rotation options and page range against a PDF without writing an output file."""
    src = _ensure_pdf(input_path)
    if isinstance(angle, bool) or not isinstance(angle, int) or angle not in _VALID_ROTATE_ANGLES:
        raise InvalidParameterError(
            "Rotation angle must be 90, 180, or 270 degrees clockwise."
        )
    if mode not in ("all", "range"):
        raise InvalidParameterError(f"Unknown rotate mode '{mode}'. Use 'all' or 'range'.")

    try:
        with src.open("rb") as in_fh:
            reader = PdfReader(in_fh)
            total_pages = len(reader.pages)
            if total_pages == 0:
                raise ConvertKitError("PDF contains no pages.")
            if mode == "range":
                parse_page_ranges((page_range or "").strip(), total_pages)
    except ConvertKitError:
        raise
    except Exception as exc:
        raise ConvertKitError(f"Failed to validate PDF rotation: {exc}") from exc


def rotate_pdf(
    input_path: str | Path,
    angle: int = 90,
    mode: RotateMode = "all",
    page_range: str = "",
    output_dir: Path | None = None,
    progress_cb: ProgressCallback | None = None,
) -> PdfOperationResult:
    """Rotate all or selected 1-based pages of a PDF clockwise by 90, 180, or 270 degrees."""
    validate_pdf_rotation(input_path, angle=angle, mode=mode, page_range=page_range)
    src = _ensure_pdf(input_path)
    range_spec = (page_range or "").strip()

    writer = PdfWriter()
    try:
        with src.open("rb") as in_fh:
            reader = PdfReader(in_fh)
            total_pages = len(reader.pages)
            if total_pages == 0:
                raise ConvertKitError("PDF contains no pages.")

            if mode == "range":
                groups = parse_page_ranges(range_spec, total_pages)
                target_indices = {idx for grp in groups for idx in grp}
            else:
                target_indices = set(range(total_pages))

            writer.append(reader)
            if reader.metadata:
                meta = {
                    k: str(v)
                    for k, v in reader.metadata.items()
                    if isinstance(k, str) and v is not None and k != "/Producer"
                }
                if meta:
                    writer.add_metadata(meta)
            for idx in range(total_pages):
                if idx in target_indices:
                    _notify(
                        progress_cb,
                        idx,
                        total_pages,
                        f"Rotating page {idx + 1}/{total_pages} by {angle}°...",
                    )
                    writer.pages[idx].rotate(angle)
                else:
                    _notify(
                        progress_cb,
                        idx,
                        total_pages,
                        f"Keeping page {idx + 1}/{total_pages} unchanged...",
                    )

            out_path = _publish_pdf_atomically(
                writer,
                src,
                output_dir,
                suffix=f"_rotated_{angle}",
            )

        try:
            _notify(
                progress_cb,
                total_pages,
                total_pages,
                f"Rotated {len(target_indices)} page(s) by {angle}°.",
            )
        except Exception as exc:
            out_path.unlink(missing_ok=True)
            raise ConvertKitError("Failed to report PDF rotation completion.") from exc
    except ConvertKitError:
        raise
    except Exception as exc:
        raise ConvertKitError(f"Failed to rotate PDF: {exc}") from exc
    finally:
        writer.close()

    return PdfOperationResult(
        output_paths=[out_path],
        details=f"Rotated {len(target_indices)}/{total_pages} page(s) by {angle}° clockwise",
    )


def compress_pdf(
    input_path: str | Path,
    image_quality: int = 70,
    max_image_dpi: int = 150,
    output_dir: Path | None = None,
    progress_cb: ProgressCallback | None = None,
) -> PdfOperationResult:
    """Compress a PDF by re-encoding oversized embedded images and stripping unused objects."""
    src = _ensure_pdf(input_path)
    if not (20 <= image_quality <= 95):
        raise InvalidParameterError("Image quality must be between 20 and 95.")

    original_size = src.stat().st_size
    out_path = unique_output_path(src, suffix="_compressed", new_ext=".pdf", output_dir=output_dir)
    max_px = max(800, int(max_image_dpi * 11))

    try:
        with fitz.open(str(src)) as doc:
            total = max(1, len(doc))
            processed_xrefs: set[int] = set()

            for page_idx, page in enumerate(doc, start=1):
                _notify(progress_cb, page_idx - 1, total, f"Optimizing page {page_idx}/{total}...")
                for img_info in page.get_images(full=True):
                    xref = img_info[0]
                    smask = img_info[1]
                    if xref in processed_xrefs or smask != 0:
                        continue
                    processed_xrefs.add(xref)

                    try:
                        extracted = doc.extract_image(xref)
                    except Exception:
                        continue
                    if not extracted or not extracted.get("image"):
                        continue

                    raw_bytes: bytes = extracted["image"]
                    if len(raw_bytes) < 20_000:
                        continue

                    try:
                        with Image.open(BytesIO(raw_bytes)) as pil_img:
                            pil_img.load()
                            if pil_img.mode in ("1", "RGBA", "LA", "PA"):
                                continue
                            if pil_img.mode == "P" and "transparency" in pil_img.info:
                                continue
                            rgb = pil_img.convert("RGB") if pil_img.mode != "RGB" else pil_img.copy()
                    except Exception:
                        continue

                    if max(rgb.width, rgb.height) > max_px:
                        rgb.thumbnail((max_px, max_px), Image.Resampling.LANCZOS)

                    buf = BytesIO()
                    rgb.save(buf, format="JPEG", quality=image_quality, optimize=True)
                    new_bytes = buf.getvalue()

                    if len(new_bytes) < len(raw_bytes) * 0.92:
                        try:
                            page.replace_image(xref, stream=new_bytes)
                        except Exception:
                            continue

            doc.save(
                str(out_path),
                garbage=4,
                deflate=True,
                deflate_images=True,
                deflate_fonts=True,
                clean=True,
            )
            _notify(progress_cb, total, total, "Compression complete.")
    except ConvertKitError:
        raise
    except Exception as exc:
        raise ConvertKitError(f"Failed to compress PDF: {exc}") from exc

    new_size = out_path.stat().st_size
    if original_size > 0 and new_size < original_size:
        pct = (1.0 - (new_size / original_size)) * 100.0
        detail = (
            f"Compressed {format_file_size(original_size)} -> {format_file_size(new_size)} "
            f"({pct:.1f}% reduction)"
        )
    else:
        detail = f"Saved optimized copy ({format_file_size(new_size)}; file was already compact)"

    return PdfOperationResult(output_paths=[out_path], details=detail)


def pdf_to_docx(
    input_path: str | Path,
    output_dir: Path | None = None,
    progress_cb: ProgressCallback | None = None,
) -> PdfOperationResult:
    """Convert a PDF document into an editable Word (.docx) file using pdf2docx."""
    src = _ensure_pdf(input_path)
    out_path = unique_output_path(src, suffix="", new_ext=".docx", output_dir=output_dir)

    try:
        from pdf2docx import Converter
    except ImportError as exc:
        raise ConvertKitError(
            "PDF to Word requires 'pdf2docx'. Install it with: pip install pdf2docx"
        ) from exc

    _notify(progress_cb, 0, 1, f"Converting {src.name} to Word...")
    converter = Converter(str(src))
    try:
        converter.convert(str(out_path), start=0, end=None, multi_processing=False)
    except Exception as exc:
        raise ConvertKitError(f"Failed to convert PDF to DOCX: {exc}") from exc
    finally:
        converter.close()

    _notify(progress_cb, 1, 1, f"Saved {out_path.name}.")
    return PdfOperationResult(
        output_paths=[out_path],
        details=f"Converted to Word document ({out_path.name})",
    )


def _compute_slide_inches(page_rect: fitz.Rect) -> tuple[float, float, float]:
    """Return (slide_w_in, slide_h_in, scale_factor) clamped to PowerPoint limits."""
    w_in = max(1.0, page_rect.width / 72.0)
    h_in = max(1.0, page_rect.height / 72.0)
    max_side = max(w_in, h_in)
    if max_side > _MAX_PPTX_INCHES:
        factor = _MAX_PPTX_INCHES / max_side
        return (w_in * factor, h_in * factor, factor)
    return (w_in, h_in, 1.0)


def _int_to_rgb(color_int: int) -> RGBColor:
    """Convert PyMuPDF 24-bit integer RGB color to python-pptx RGBColor."""
    r = (color_int >> 16) & 0xFF
    g = (color_int >> 8) & 0xFF
    b = color_int & 0xFF
    return RGBColor(r, g, b)


def pdf_to_pptx(
    input_path: str | Path,
    mode: PptxMode = "image",
    dpi: int = 200,
    output_dir: Path | None = None,
    progress_cb: ProgressCallback | None = None,
) -> PdfOperationResult:
    """Convert a PDF to PowerPoint (.pptx) in 'image' mode or editable 'text' mode."""
    src = _ensure_pdf(input_path)
    if mode not in ("image", "text"):
        raise InvalidParameterError("PPTX mode must be 'image' or 'text'.")
    if mode == "image" and not (72 <= dpi <= 400):
        raise InvalidParameterError("PPTX image DPI must be between 72 and 400.")

    out_path = unique_output_path(
        src,
        suffix="" if mode == "image" else "_editable",
        new_ext=".pptx",
        output_dir=output_dir,
    )

    try:
        with fitz.open(str(src)) as doc:
            total = len(doc)
            if total == 0:
                raise ConvertKitError("PDF contains no pages.")

            prs = Presentation()
            first_rect = doc[0].rect
            slide_w_in, slide_h_in, _ = _compute_slide_inches(first_rect)
            prs.slide_width = Inches(slide_w_in)
            prs.slide_height = Inches(slide_h_in)
            blank_layout = prs.slide_layouts[6]

            if mode == "image":
                scale = dpi / 72.0
                matrix = fitz.Matrix(scale, scale)
                for idx, page in enumerate(doc, start=1):
                    _notify(progress_cb, idx - 1, total, f"Rendering slide {idx}/{total}...")
                    slide = prs.slides.add_slide(blank_layout)
                    pix = page.get_pixmap(matrix=matrix, alpha=False)
                    img_stream = BytesIO(pix.tobytes("png"))

                    page_ratio = pix.width / max(1, pix.height)
                    slide_ratio = slide_w_in / slide_h_in
                    if page_ratio >= slide_ratio:
                        pic_w = slide_w_in
                        pic_h = slide_w_in / page_ratio
                        left = 0.0
                        top = (slide_h_in - pic_h) / 2.0
                    else:
                        pic_h = slide_h_in
                        pic_w = slide_h_in * page_ratio
                        left = (slide_w_in - pic_w) / 2.0
                        top = 0.0

                    slide.shapes.add_picture(
                        img_stream,
                        Inches(left),
                        Inches(top),
                        width=Inches(pic_w),
                        height=Inches(pic_h),
                    )
            else:
                for idx, page in enumerate(doc, start=1):
                    _notify(progress_cb, idx - 1, total, f"Extracting slide {idx}/{total}...")
                    slide = prs.slides.add_slide(blank_layout)
                    page_rect = page.rect

                    uniform_scale = min(
                        slide_w_in / max(1.0, page_rect.width),
                        slide_h_in / max(1.0, page_rect.height),
                    )
                    offset_x = (slide_w_in - page_rect.width * uniform_scale) / 2.0
                    offset_y = (slide_h_in - page_rect.height * uniform_scale) / 2.0
                    font_scale = uniform_scale * 72.0

                    page_dict = page.get_text("dict")
                    blocks = page_dict.get("blocks", [])

                    for block in blocks:
                        if block.get("type") != 1:
                            continue
                        raw_img = block.get("image")
                        bbox = block.get("bbox")
                        if not raw_img or not bbox:
                            continue
                        x0, y0, x1, y1 = bbox
                        bw = max(0.1, (x1 - x0) * uniform_scale)
                        bh = max(0.1, (y1 - y0) * uniform_scale)
                        try:
                            with Image.open(BytesIO(raw_img)) as pil_img:
                                pil_img.load()
                                pil_img = ImageOps.exif_transpose(pil_img)
                                png_buf = BytesIO()
                                save_img = (
                                    pil_img.convert("RGBA")
                                    if pil_img.mode not in ("RGB", "RGBA")
                                    else pil_img
                                )
                                save_img.save(png_buf, format="PNG")
                                png_buf.seek(0)
                            slide.shapes.add_picture(
                                png_buf,
                                Inches(max(0.0, offset_x + x0 * uniform_scale)),
                                Inches(max(0.0, offset_y + y0 * uniform_scale)),
                                width=Inches(bw),
                                height=Inches(bh),
                            )
                        except Exception:
                            continue

                    for block in blocks:
                        if block.get("type") != 0:
                            continue
                        lines = block.get("lines", [])
                        bbox = block.get("bbox")
                        if not lines or not bbox:
                            continue

                        x0, y0, x1, y1 = bbox
                        bw = max(0.25, (x1 - x0) * uniform_scale)
                        bh = max(0.2, (y1 - y0) * uniform_scale)
                        textbox = slide.shapes.add_textbox(
                            Inches(max(0.0, offset_x + x0 * uniform_scale)),
                            Inches(max(0.0, offset_y + y0 * uniform_scale)),
                            Inches(bw),
                            Inches(bh),
                        )
                        tf = textbox.text_frame
                        tf.word_wrap = True
                        tf.margin_left = Inches(0.02)
                        tf.margin_right = Inches(0.02)
                        tf.margin_top = Inches(0.01)
                        tf.margin_bottom = Inches(0.01)

                        first_para = True
                        for line in lines:
                            spans = line.get("spans", [])
                            if not spans:
                                continue
                            para = tf.paragraphs[0] if first_para else tf.add_paragraph()
                            first_para = False
                            for span in spans:
                                text = span.get("text", "")
                                if not text:
                                    continue
                                run = para.add_run()
                                run.text = text
                                size_pt = float(span.get("size", 12.0)) * font_scale
                                run.font.size = Pt(max(6.0, min(144.0, size_pt)))
                                flags = int(span.get("flags", 0))
                                run.font.bold = bool(flags & 16)
                                run.font.italic = bool(flags & 2)
                                color_val = span.get("color")
                                if isinstance(color_val, int):
                                    run.font.color.rgb = _int_to_rgb(color_val)

            prs.save(str(out_path))
            _notify(progress_cb, total, total, f"Saved {out_path.name}.")
    except ConvertKitError:
        raise
    except Exception as exc:
        raise ConvertKitError(f"Failed to convert PDF to PPTX: {exc}") from exc

    mode_label = "Image mode" if mode == "image" else "Editable text mode"
    return PdfOperationResult(
        output_paths=[out_path],
        details=f"Exported {total} slide(s) to PowerPoint ({mode_label})",
    )
