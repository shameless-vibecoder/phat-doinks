"""Tests for image and video encoding helpers."""

import base64
from unittest.mock import patch

from PIL import Image
import pytest

from meme_sorter.media import encode_image, extract_video_frames
from meme_sorter.models import VideoConfig


def test_encode_image_converts_bmp_and_gif_to_png(tmp_path):
    bmp_path = tmp_path / "sample.bmp"
    gif_path = tmp_path / "sample.gif"
    img = Image.new("RGB", (64, 48), color=(120, 40, 200))
    img.save(bmp_path, format="BMP")
    img.save(gif_path, format="GIF")

    for path in (bmp_path, gif_path):
        b64 = encode_image(path, {".mp4"})
        raw = base64.b64decode(b64)
        assert raw.startswith(b"\x89PNG\r\n\x1a\n")


def test_extract_video_frames_requires_ffmpeg(tmp_path):
    vid = tmp_path / "clip.mp4"
    vid.write_bytes(b"not-a-real-video")

    with patch("meme_sorter.media.shutil.which", return_value=None):
        with pytest.raises(RuntimeError, match="ffmpeg is not installed"):
            extract_video_frames(vid, VideoConfig(num_frames=1))


def test_extract_video_frames_single_frame_no_zero_division(tmp_path):
    vid = tmp_path / "clip.mp4"
    vid.write_bytes(b"fake")

    def fake_run(cmd, **kwargs):
        if "ffprobe" in cmd[0]:
            class R:
                stdout = '{"format": {"duration": "10.0"}}'
            return R()
        # ffmpeg writes a valid PNG to the last arg
        out_path = cmd[-1]
        Image.new("RGB", (320, 180), color=(10, 20, 30)).save(out_path, format="PNG")
        return None

    with patch("meme_sorter.media.shutil.which", side_effect=lambda name: f"/usr/bin/{name}"):
        with patch("meme_sorter.media.subprocess.run", side_effect=fake_run):
            grid_bytes = extract_video_frames(vid, VideoConfig(num_frames=1, thumbnail_size=160))

    assert grid_bytes is not None
    assert grid_bytes.startswith(b"\x89PNG\r\n\x1a\n")
