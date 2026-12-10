"""Validate, orient and measure the one uploaded meal photo."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

from app.config import Settings
from app.core.constants import (
    BLUR_FLAG,
    BLUR_FLOOR,
    BLUR_RANGE,
    MAX_IMAGE_PIXELS,
    MAX_LUMA,
    MIN_IMAGE_SIDE,
    MIN_LUMA,
    REFERENCE_SHORTEST_SIDE,
)
from app.core.errors import PipelineError
from app.core.schemas import ImageInfo

SUPPORTED_FORMATS = {"JPEG", "PNG", "WEBP"}


@dataclass(frozen=True)
class PreparedImage:
    data: bytes
    sha256: str
    phash: str
    info: ImageInfo


def _info(image: Image.Image) -> ImageInfo:
    pixels = np.asarray(image.convert("L"), dtype=np.float32)
    center = pixels[1:-1, 1:-1]
    laplacian = (
        pixels[:-2, 1:-1] + pixels[2:, 1:-1] + pixels[1:-1, :-2] + pixels[1:-1, 2:] - 4 * center
    )
    blur = min(1.0, max(0.0, (float(laplacian.var()) - BLUR_FLOOR) / BLUR_RANGE))
    luma = float(pixels.mean())
    resolution = min(1.0, min(image.size) / REFERENCE_SHORTEST_SIDE)
    quality = 0.5 * blur + 0.3 * max(0.0, 1 - abs(luma - 128) / 128) + 0.2 * resolution
    info = ImageInfo(width=image.width, height=image.height, quality=round(quality, 4))
    if blur < BLUR_FLAG:
        info.quality_flags.append("blurry")
    if luma < MIN_LUMA:
        info.quality_flags.append("dark")
    if luma > MAX_LUMA:
        info.quality_flags.append("overexposed")
    if resolution < 0.5:
        info.quality_flags.append("low_resolution")
    return info


def _fingerprint(image: Image.Image) -> str:
    pixels = np.asarray(image.convert("L").resize((9, 8), Image.Resampling.LANCZOS))
    bits = np.packbits((pixels[:, 1:] > pixels[:, :-1]).ravel())
    return bits.tobytes().hex()


def prepare_image(data: bytes, config: Settings) -> PreparedImage:
    if len(data) > config.max_upload_mb * 1024**2:
        raise PipelineError(
            "IMAGE_TOO_LARGE", 413, f"Upload a photo up to {config.max_upload_mb} MB."
        )
    try:
        with Image.open(BytesIO(data), formats=sorted(SUPPORTED_FORMATS)) as original:
            if min(original.size) < MIN_IMAGE_SIDE:
                raise PipelineError(
                    "IMAGE_TOO_SMALL", 422, f"Both sides must be at least {MIN_IMAGE_SIDE} pixels."
                )
            if original.width * original.height > MAX_IMAGE_PIXELS:
                raise PipelineError("IMAGE_TOO_LARGE", 413, "The photo has too many pixels.")
            image = ImageOps.exif_transpose(original).convert("RGB")
            image.thumbnail(
                (config.max_image_side, config.max_image_side), Image.Resampling.LANCZOS
            )
            output = BytesIO()
            image.save(output, format="JPEG", quality=90)
            return PreparedImage(
                output.getvalue(), sha256(data).hexdigest(), _fingerprint(image), _info(image)
            )
    except Image.DecompressionBombError as exc:
        raise PipelineError("IMAGE_TOO_LARGE", 413, "The photo has too many pixels.") from exc
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        raise PipelineError(
            "IMAGE_UNREADABLE", 422, "Upload a readable JPEG, PNG or WebP photo."
        ) from exc
