from __future__ import annotations

from io import BytesIO

import pytest
from PIL import Image, ImageDraw, ImageFilter

from app.config import Settings
from app.core.constants import MIN_IMAGE_SIDE
from app.core.errors import PipelineError
from app.core.intake import prepare_image


def _image_bytes(
    size: tuple[int, int] = (512, 512),
    *,
    fmt: str = "PNG",
    mode: str = "RGB",
    luma: int = 128,
    blur_radius: float = 0.0,
    exif_orientation: int | None = None,
) -> bytes:
    image = Image.new("RGB", size, (luma, luma, luma))
    draw = ImageDraw.Draw(image)
    draw.rectangle(
        (size[0] * 0.15, size[1] * 0.15, size[0] * 0.85, size[1] * 0.85),
        fill=(min(255, luma + 40), max(0, luma - 30), luma),
    )
    draw.ellipse(
        (size[0] * 0.25, size[1] * 0.25, size[0] * 0.75, size[1] * 0.75),
        fill=(max(0, luma - 50), min(255, luma + 20), max(0, luma - 20)),
    )
    hi = min(255, luma + 80)
    lo = max(0, luma - 80)
    for y in range(0, size[1], 12):
        for x in range(0, size[0], 12):
            if (x // 12 + y // 12) % 2 == 0:
                draw.rectangle((x, y, x + 5, y + 5), fill=(hi, hi, hi))
            else:
                draw.rectangle((x, y, x + 5, y + 5), fill=(lo, lo, lo))
    if blur_radius > 0:
        image = image.filter(ImageFilter.GaussianBlur(radius=blur_radius))
    if mode != "RGB":
        image = image.convert(mode)
    out = BytesIO()
    if exif_orientation is not None:
        exif = Image.Exif()
        exif[274] = exif_orientation
        image.save(out, format=fmt, exif=exif)
    else:
        image.save(out, format=fmt)
    return out.getvalue()


def test_prepare_image_normalizes_exif_grayscale_and_dimensions() -> None:
    cfg = Settings(max_image_side=512)
    # 800x400 with EXIF orientation=6 (90 deg CW rotation) -> becomes 400x800, resized to 256x512.
    rotated = _image_bytes((800, 400), fmt="JPEG", exif_orientation=6)
    prepared = prepare_image(rotated, cfg)
    assert prepared.info.width == 256
    assert prepared.info.height == 512
    assert len(prepared.sha256) == 64
    assert len(prepared.phash) == 16

    gray = prepare_image(_image_bytes((400, 400), mode="L"), cfg)
    assert gray.info.width == 400
    assert gray.info.height == 400


def test_prepare_image_rejects_small_unreadable_and_oversized() -> None:
    cfg = Settings(max_upload_mb=1)
    with pytest.raises(PipelineError) as small:
        prepare_image(_image_bytes((MIN_IMAGE_SIDE - 1, 512)), cfg)
    assert small.value.code == "IMAGE_TOO_SMALL"

    with pytest.raises(PipelineError) as bad:
        prepare_image(b"not an image at all", cfg)
    assert bad.value.code == "IMAGE_UNREADABLE"

    with pytest.raises(PipelineError) as large:
        prepare_image(b"0" * (1024 * 1024 + 1), cfg)
    assert large.value.code == "IMAGE_TOO_LARGE"


def test_prepare_image_quality_flags_and_blur_monotonicity() -> None:
    cfg = Settings()
    sharp = prepare_image(_image_bytes((720, 720), luma=128, blur_radius=0.0), cfg)
    blurry = prepare_image(_image_bytes((720, 720), luma=128, blur_radius=6.0), cfg)
    assert "blurry" not in sharp.info.quality_flags
    assert sharp.info.quality > blurry.info.quality
    assert "blurry" in blurry.info.quality_flags

    dark = prepare_image(_image_bytes((720, 720), luma=15), cfg)
    assert "dark" in dark.info.quality_flags

    bright = prepare_image(_image_bytes((720, 720), luma=240), cfg)
    assert "overexposed" in bright.info.quality_flags

    low_res = prepare_image(_image_bytes((300, 300), luma=128), cfg)
    assert "low_resolution" in low_res.info.quality_flags
