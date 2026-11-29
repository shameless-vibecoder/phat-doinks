"""Image and video encoding for vision model input."""

import base64
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from PIL import Image, ImageOps

from meme_sorter.models import VideoConfig

MAX_RAW_IMAGE_BYTES = 3_750_000  # Fits comfortably under Claude's 5 MB base64 cap
_CONVERT_EXTENSIONS = {".gif", ".bmp", ".tiff", ".tif"}


def _is_standard_web_image(header: bytes) -> bool:
    """Return True if magic bytes are PNG, JPEG, GIF, or WEBP."""
    return (
        header.startswith(b"\x89PNG\r\n\x1a\n")
        or header.startswith(b"\xff\xd8\xff")
        or header.startswith(b"GIF87a")
        or header.startswith(b"GIF89a")
        or (header.startswith(b"RIFF") and b"WEBP" in header[:12])
    )


def _downscale_pil_image(img: Image.Image, max_bytes: int = MAX_RAW_IMAGE_BYTES) -> bytes:
    """Downscale a PIL image proportionally until its JPEG bytes fit within max_bytes."""
    img = ImageOps.exif_transpose(img).convert("RGB")
    for scale in (1.0, 0.75, 0.5, 0.35, 0.25, 0.15):
        w = max(1, int(img.width * scale))
        h = max(1, int(img.height * scale))
        resized = img if scale == 1.0 else img.resize((w, h), Image.LANCZOS)
        buf = io.BytesIO()
        resized.save(buf, format="JPEG", quality=85)
        if buf.tell() <= max_bytes:
            return buf.getvalue()

    resized = img.copy()
    resized.thumbnail((1024, 1024), Image.LANCZOS)
    buf = io.BytesIO()
    resized.save(buf, format="JPEG", quality=70)
    return buf.getvalue()


def _downscale_encode(path: Path, max_bytes: int = MAX_RAW_IMAGE_BYTES) -> str:
    """Downscale an image file until it fits within max_bytes for base64 encoding."""
    with Image.open(path) as img:
        data = _downscale_pil_image(img, max_bytes=max_bytes)
    return base64.b64encode(data).decode("utf-8")


def extract_video_frames(
    path: Path, config: VideoConfig | None = None
) -> bytes | None:
    """Extract evenly spaced frames from a video and stitch into a grid as PNG/JPEG bytes."""
    if config is None:
        config = VideoConfig()

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError(
            "ffmpeg is not installed or not on PATH (required for video classification)"
        )

    num_frames = max(1, int(config.num_frames))
    thumb_size = max(64, int(config.thumbnail_size))

    duration = 5.0
    ffprobe_bin = shutil.which("ffprobe")
    if ffprobe_bin:
        try:
            result = subprocess.run(
                [
                    ffprobe_bin, "-v", "quiet", "-print_format", "json",
                    "-show_format", str(path),
                ],
                capture_output=True, text=True, timeout=10,
            )
            parsed = json.loads(result.stdout or "{}")
            duration = float(parsed.get("format", {}).get("duration", 5.0))
            if duration <= 0:
                duration = 5.0
        except Exception:
            duration = 5.0

    start = duration * 0.1
    end = duration * 0.9
    if num_frames <= 1 or end <= start:
        timestamps = [duration * 0.5]
    else:
        timestamps = [
            start + (end - start) * i / (num_frames - 1)
            for i in range(num_frames)
        ]

    frames: list[Image.Image] = []
    for ts in timestamps:
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
            tmp_path = tmp.name
        try:
            subprocess.run(
                [
                    ffmpeg_bin, "-y", "-ss", str(ts), "-i", str(path),
                    "-frames:v", "1", tmp_path,
                ],
                capture_output=True, timeout=15,
            )
            if os.path.getsize(tmp_path) > 0:
                with Image.open(tmp_path) as raw_frame:
                    frames.append(raw_frame.convert("RGB"))
        except Exception:
            pass
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    if not frames:
        return None

    # Aspect-ratio-preserving thumbnail sizing
    w, h = frames[0].size
    scale = min(thumb_size / w, thumb_size / h, 1.0)
    thumb_w = max(1, int(round(w * scale)))
    thumb_h = max(1, int(round(h * scale)))
    resized_frames = [f.resize((thumb_w, thumb_h), Image.LANCZOS) for f in frames]

    cols = 2 if len(resized_frames) >= 2 else 1
    rows = (len(resized_frames) + cols - 1) // cols
    grid = Image.new("RGB", (thumb_w * cols, thumb_h * rows))
    for i, frame in enumerate(resized_frames):
        grid.paste(frame, ((i % cols) * thumb_w, (i // cols) * thumb_h))

    buf = io.BytesIO()
    grid.save(buf, format="PNG")
    if buf.tell() > MAX_RAW_IMAGE_BYTES:
        return _downscale_pil_image(grid, max_bytes=MAX_RAW_IMAGE_BYTES)
    return buf.getvalue()


def encode_image(
    path: Path,
    video_extensions: set[str],
    video_config: VideoConfig | None = None,
) -> str:
    """Encode an image or video to a base64 string compatible with vision APIs."""
    suffix = path.suffix.lower()

    if suffix in video_extensions:
        grid_bytes = extract_video_frames(path, video_config)
        if grid_bytes:
            return base64.b64encode(grid_bytes).decode("utf-8")
        raise ValueError("Could not extract frames from video")

    if suffix in _CONVERT_EXTENSIONS:
        with Image.open(path) as img:
            rgb = ImageOps.exif_transpose(img).convert("RGB")
            buf = io.BytesIO()
            rgb.save(buf, format="PNG")
            if buf.tell() > MAX_RAW_IMAGE_BYTES:
                data = _downscale_pil_image(rgb, max_bytes=MAX_RAW_IMAGE_BYTES)
            else:
                data = buf.getvalue()
        return base64.b64encode(data).decode("utf-8")

    file_size = path.stat().st_size
    if file_size > MAX_RAW_IMAGE_BYTES:
        return _downscale_encode(path, max_bytes=MAX_RAW_IMAGE_BYTES)

    raw_bytes = path.read_bytes()
    if not _is_standard_web_image(raw_bytes[:12]):
        # Convert unusual/misnamed formats (e.g., BMP/TIFF saved as .jpg) to PNG
        with Image.open(io.BytesIO(raw_bytes)) as img:
            rgb = ImageOps.exif_transpose(img).convert("RGB")
            buf = io.BytesIO()
            rgb.save(buf, format="PNG")
            data = (
                _downscale_pil_image(rgb, max_bytes=MAX_RAW_IMAGE_BYTES)
                if buf.tell() > MAX_RAW_IMAGE_BYTES
                else buf.getvalue()
            )
        return base64.b64encode(data).decode("utf-8")

    return base64.b64encode(raw_bytes).decode("utf-8")
