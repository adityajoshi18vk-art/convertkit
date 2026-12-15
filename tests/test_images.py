"""Unit tests for convertkit.core.images."""

from __future__ import annotations

import random
from pathlib import Path

import pytest
from PIL import Image

from convertkit.core.images import (
    RESIZE_PRESETS,
    compress_image_to_size,
    convert_image,
    resize_image,
    resize_image_preset,
    strip_exif,
)
from convertkit.core.utils import InvalidParameterError, UnsupportedFormatError


def _make_rgba_png(path: Path, size: tuple[int, int] = (200, 120)) -> Path:
    """Create a PNG with transparent outer area and an opaque red center."""
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    for x in range(size[0] // 4, 3 * size[0] // 4):
        for y in range(size[1] // 4, 3 * size[1] // 4):
            img.putpixel((x, y), (220, 40, 40, 255))
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, format="PNG")
    return path


def _make_noisy_rgb_png(path: Path, size: tuple[int, int] = (900, 600)) -> Path:
    """Create a high-entropy RGB image suitable for testing size-targeted compression."""
    rng = random.Random(42)
    raw = bytes(rng.getrandbits(8) for _ in range(size[0] * size[1] * 3))
    img = Image.frombytes("RGB", size, raw)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, format="PNG")
    return path


def test_convert_png_transparency_to_jpeg_uses_white_background(tmp_path: Path) -> None:
    src = _make_rgba_png(tmp_path / "logo.png")
    res = convert_image(src, target_format="jpg")

    assert res.output_path.exists()
    assert res.output_path.suffix == ".jpg"
    assert res.output_path != src

    with Image.open(res.output_path) as out:
        assert out.mode == "RGB"
        corner = out.getpixel((5, 5))
        center = out.getpixel((100, 60))
        assert all(c >= 250 for c in corner)
        assert center[0] > 180 and center[1] < 80


def test_convert_never_overwrites_existing_output(tmp_path: Path) -> None:
    src = _make_rgba_png(tmp_path / "sample.png")
    first = convert_image(src, target_format="webp")
    second = convert_image(src, target_format="webp")

    assert first.output_path.exists()
    assert second.output_path.exists()
    assert first.output_path != second.output_path
    assert second.output_path.stem.endswith("_1")


def test_convert_unsupported_format_raises(tmp_path: Path) -> None:
    src = _make_rgba_png(tmp_path / "sample.png")
    with pytest.raises(UnsupportedFormatError):
        convert_image(src, target_format="xyz")


def test_resize_exact_keep_aspect_and_stretch(tmp_path: Path) -> None:
    src = _make_rgba_png(tmp_path / "banner.png", size=(400, 200))

    fit_res = resize_image(src, width=200, height=200, keep_aspect=True, fit_mode="fit")
    assert (fit_res.width, fit_res.height) == (200, 100)

    stretch_res = resize_image(src, width=200, height=200, keep_aspect=False)
    assert (stretch_res.width, stretch_res.height) == (200, 200)

    pct_res = resize_image(src, percent=50)
    assert (pct_res.width, pct_res.height) == (200, 100)


@pytest.mark.parametrize("preset_key", list(RESIZE_PRESETS.keys()))
def test_resize_presets_produce_exact_target_dimensions(tmp_path: Path, preset_key: str) -> None:
    _label, expected_w, expected_h = RESIZE_PRESETS[preset_key]
    src = _make_rgba_png(tmp_path / "photo.png", size=(600, 400))

    res = resize_image_preset(src, preset_key=preset_key, fit_mode="fill")
    assert res.output_path.exists()
    assert (res.width, res.height) == (expected_w, expected_h)


def test_compress_image_to_target_size(tmp_path: Path) -> None:
    src = _make_noisy_rgb_png(tmp_path / "detailed.png", size=(800, 600))
    target_kb = 60

    res = compress_image_to_size(src, target_kb=target_kb)
    assert res.output_path.exists()
    assert res.output_path.suffix == ".jpg"
    assert res.output_size <= target_kb * 1024

    with pytest.raises(InvalidParameterError):
        compress_image_to_size(src, target_kb=0)


def test_strip_exif_removes_metadata(tmp_path: Path) -> None:
    src = tmp_path / "camera_photo.jpg"
    img = Image.new("RGB", (160, 120), (30, 120, 200))
    exif = img.getexif()
    exif[271] = "TestCameraCorp"
    exif[272] = "Model X100"
    img.save(src, format="JPEG", exif=exif.tobytes())

    with Image.open(src) as before:
        assert before.getexif().get(271) == "TestCameraCorp"

    res = strip_exif(src)
    assert res.output_path.exists()
    with Image.open(res.output_path) as after:
        assert len(after.getexif()) == 0


def test_unicode_and_spaces_in_paths(tmp_path: Path) -> None:
    nested = tmp_path / "My Photos 日本語" / "café 2026 image.png"
    _make_rgba_png(nested, size=(120, 80))

    res = convert_image(nested, target_format="bmp")
    assert res.output_path.exists()
    assert res.output_path.parent == nested.parent
    assert res.output_path.suffix == ".bmp"


def test_convert_16bit_grayscale_png_does_not_clip_white(tmp_path: Path) -> None:
    src = tmp_path / "depth16.png"
    img = Image.new("I;16", (64, 64), 32768)
    img.save(src, format="PNG")

    res = convert_image(src, target_format="jpg")
    assert res.output_path.exists()
    with Image.open(res.output_path) as out:
        r, g, b = out.getpixel((32, 32))
        assert 115 <= r <= 140 and 115 <= g <= 140 and 115 <= b <= 140


def test_compress_panoramic_preserves_aspect_ratio(tmp_path: Path) -> None:
    src = _make_noisy_rgb_png(tmp_path / "pano.png", size=(1600, 200))
    res = compress_image_to_size(src, target_kb=25)
    assert res.output_size <= 25 * 1024
    expected_ratio = 1600 / 200
    actual_ratio = res.width / max(1, res.height)
    assert abs(actual_ratio - expected_ratio) < 0.35
