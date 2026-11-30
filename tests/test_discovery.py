"""Tests for local server discovery and OpenAI-compatible local backend."""

from unittest.mock import MagicMock, patch

from click.testing import CliRunner
import requests

from meme_sorter.classifier import classify_image
from meme_sorter.cli import main
from meme_sorter.config import build_app_config, init_meme_dir, save_config
from meme_sorter.discovery import (
    DiscoveredModel,
    DiscoveredServer,
    detect_local_servers,
    is_likely_vision_model,
    pick_best_model,
    probe_ollama,
    probe_openai_compatible,
)


def test_is_likely_vision_model():
    assert is_likely_vision_model("llama3.2-vision:latest") is True
    assert is_likely_vision_model("qwen2.5vl:7b") is True
    assert is_likely_vision_model("gemma3:12b") is True
    assert is_likely_vision_model("mistral-7b-instruct") is False


def test_probe_ollama_sorts_vision_first():
    resp = MagicMock()
    resp.raise_for_status.return_value = None
    resp.json.return_value = {
        "models": [
            {"name": "llama3.1:8b", "size": 4_800_000_000},
            {"name": "qwen2.5vl:7b", "size": 6_000_000_000},
            {"name": "gemma3:12b", "size": 8_100_000_000},
        ]
    }
    with patch("meme_sorter.discovery.requests.get", return_value=resp):
        srv = probe_ollama("http://localhost:11434")

    assert srv.ok is True
    assert srv.backend == "ollama"
    assert [m.id for m in srv.models] == ["gemma3:12b", "qwen2.5vl:7b", "llama3.1:8b"]
    assert "vision" in srv.models[0].display_label()
    assert "GB" in srv.models[0].display_label()
    assert pick_best_model(srv.models) == "gemma3:12b"
    assert pick_best_model(srv.models, current="llama3.1:8b") == "llama3.1:8b"


def test_probe_openai_compatible_lm_studio():
    resp = MagicMock()
    resp.raise_for_status.return_value = None
    resp.json.return_value = {
        "data": [
            {"id": "qwen2.5-coder-7b"},
            {"id": "mlx-community/Qwen2.5-VL-7B-Instruct-4bit"},
        ]
    }
    with patch("meme_sorter.discovery.requests.get", return_value=resp):
        srv = probe_openai_compatible("http://localhost:1234/v1", name="LM Studio")

    assert srv.ok is True
    assert srv.backend == "local"
    assert srv.models[0].id == "mlx-community/Qwen2.5-VL-7B-Instruct-4bit"
    assert srv.models[0].likely_vision is True


def test_detect_local_servers_filters_unreachable():
    def fake_ollama(url, timeout=1.2):
        return DiscoveredServer(backend="ollama", name="Ollama", endpoint=url, error="refused")

    def fake_oai(url, name="Local Server", api_key="", timeout=1.2):
        if ":1234" in url:
            return DiscoveredServer(
                backend="local",
                name=name,
                endpoint=url,
                models=[DiscoveredModel(id="llava-v1.6", likely_vision=True)],
            )
        return DiscoveredServer(backend="local", name=name, endpoint=url, error="refused")

    with (
        patch("meme_sorter.discovery.probe_ollama", side_effect=fake_ollama),
        patch("meme_sorter.discovery.probe_openai_compatible", side_effect=fake_oai),
    ):
        found = detect_local_servers()

    assert len(found) == 1
    assert found[0].name == "LM Studio"
    assert found[0].models[0].id == "llava-v1.6"


def test_local_backend_classify_no_api_key_and_response_format_retry(tmp_meme_dir, sample_config):
    sample_config.backend = "local"
    sample_config.local.base_url = "http://localhost:1234/v1"
    sample_config.local.model = "qwen2.5-vl-7b"
    sample_config.local.api_key = ""

    # First response rejects response_format; second succeeds cleanly without it
    resp_400 = MagicMock(status_code=400, text="Unsupported parameter: response_format")
    resp_200 = MagicMock(status_code=200)
    resp_200.raise_for_status.return_value = None
    resp_200.json.return_value = {
        "choices": [
            {"message": {"content": '{"category": "Gaming", "slug": "local_meme", "confidence": 0.9}'}}
        ]
    }

    with patch("meme_sorter.classifier.requests.post", side_effect=[resp_400, resp_200]) as mock_post:
        res = classify_image(tmp_meme_dir / "meme_0.jpg", "prompt", sample_config)

    assert res.error is None
    assert res.category == "Gaming"
    assert res.filename == "local_meme"
    assert "Authorization" not in mock_post.call_args_list[0].kwargs["headers"]
    assert "response_format" not in mock_post.call_args_list[1].kwargs["json"]


def test_local_backend_missing_model_and_connection_error_are_fatal(tmp_meme_dir, sample_config):
    sample_config.backend = "local"
    sample_config.local.model = ""
    res = classify_image(tmp_meme_dir / "meme_0.jpg", "prompt", sample_config)
    assert res.fatal is True
    assert "No local model selected" in res.error

    sample_config.local.model = "llava"
    with patch("meme_sorter.classifier.requests.post", side_effect=requests.exceptions.ConnectionError("refused")):
        res2 = classify_image(tmp_meme_dir / "meme_0.jpg", "prompt", sample_config)
    assert res2.fatal is True
    assert "Cannot connect to local server" in res2.error


def test_local_config_round_trip(tmp_path):
    init_meme_dir(tmp_path)
    cfg = build_app_config(
        tmp_path,
        {
            "backend": "local",
            "endpoint": "http://localhost:8080/v1",
            "model": "gemma-3-12b-it",
        },
    )
    save_config(tmp_path, cfg)

    reloaded = build_app_config(tmp_path)
    assert reloaded.backend == "local"
    assert reloaded.local.base_url == "http://localhost:8080/v1"
    assert reloaded.local.model == "gemma-3-12b-it"


def test_cli_models_command():
    fake_servers = [
        DiscoveredServer(
            backend="local",
            name="LM Studio",
            endpoint="http://localhost:1234/v1",
            models=[DiscoveredModel(id="qwen2.5-vl-7b", likely_vision=True)],
        )
    ]
    runner = CliRunner()
    with patch("meme_sorter.discovery.detect_local_servers", return_value=fake_servers):
        res = runner.invoke(main, ["models"])
    assert res.exit_code == 0
    assert "LM Studio" in res.output
    assert "qwen2.5-vl-7b" in res.output
