"""Tests for prompt building, JSON extraction, and vision backend error handling."""

from unittest.mock import MagicMock, patch

import requests

from meme_sorter.classifier import (
    _extract_json,
    _resolve_category,
    classify_image,
    strip_external_id_prefix,
)
from meme_sorter.models import AppConfig, Category
from meme_sorter.prompt import build_prompt


def test_extract_json_handles_nested_prose_and_fences():
    prose = (
        'Here is the result:\n'
        '{"category": "Gaming", "slug": "dark_souls", "confidence": 0.92, '
        '"reference_candidates": [{"name": "Dark Souls", "score": 0.95}]}\n'
        "Hope that helps!"
    )
    parsed = _extract_json(prose)
    assert parsed is not None
    assert parsed["category"] == "Gaming"
    assert parsed["reference_candidates"][0]["name"] == "Dark Souls"

    fenced = '```json\n{"category": "Animals", "slug": "cat_pic"}\n```'
    assert _extract_json(fenced)["category"] == "Animals"


def test_resolve_category_reference_override_and_malformed_scores():
    cfg = AppConfig(
        categories={
            "Gaming": Category(name="Gaming", description="Games", priority=5),
            "FromSoft": Category(
                name="FromSoft",
                description="Souls",
                priority=10,
                references=["Dark Souls"],
                parent="Gaming",
            ),
            "Shitpost": Category(name="Shitpost", description="Default", priority=0),
        },
        default_category="Shitpost",
    )

    res = _resolve_category(
        {
            "category": "gaming",
            "slug": "[#000001]you_died.png",
            "confidence": "0.88",
            "reference_candidates": [
                {"name": "BadScore", "score": None},
                {"name": "Dark Souls", "score": "0.95"},
            ],
        },
        cfg,
    )
    assert res.is_meme is True
    assert res.category == "FromSoft"
    assert res.filename == "you_died"
    assert res.confidence == 0.88


def test_build_prompt_orders_categories_by_priority():
    cfg = AppConfig(
        categories={
            "Low": Category(name="Low", description="low", priority=1),
            "High": Category(name="High", description="high", priority=50),
            "Mid": Category(name="Mid", description="mid", priority=5),
        },
        default_category="Low",
    )
    prompt = build_prompt(cfg)
    assert prompt.index("- High") < prompt.index("- Mid") < prompt.index("- Low")


def test_strip_external_id_prefix():
    assert strip_external_id_prefix("[#000001]cat_meme") == "cat_meme"
    assert strip_external_id_prefix("[#000001][#000001]cat_meme") == "cat_meme"
    assert strip_external_id_prefix("plain_name") == "plain_name"


def test_ollama_connection_error_and_404_are_fatal(tmp_meme_dir, sample_config):
    sample_config.backend = "ollama"
    img = tmp_meme_dir / "meme_0.jpg"

    with patch("meme_sorter.classifier.requests.post", side_effect=requests.exceptions.ConnectionError("refused")):
        res = classify_image(img, "prompt", sample_config)
    assert res.fatal is True
    assert "Cannot connect to Ollama" in res.error

    resp_404 = MagicMock(status_code=404, text="model not found")
    with patch("meme_sorter.classifier.requests.post", return_value=resp_404):
        res = classify_image(img, "prompt", sample_config)
    assert res.fatal is True
    assert "ollama pull" in res.error


def test_openai_missing_key_is_fatal(tmp_meme_dir, sample_config, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    sample_config.backend = "openai"
    sample_config.openai.api_key = ""
    res = classify_image(tmp_meme_dir / "meme_0.jpg", "prompt", sample_config)
    assert res.fatal is True
    assert "No OpenAI API key" in res.error


def test_openai_compatible_chat_completions_fallback(tmp_meme_dir, sample_config):
    sample_config.backend = "openai"
    sample_config.openai.api_key = "test-key"
    sample_config.openai.base_url = "http://localhost:8080/v1"

    resp_404 = MagicMock(status_code=404, text="Not Found")
    resp_200 = MagicMock(status_code=200)
    resp_200.raise_for_status.return_value = None
    resp_200.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": '{"category": "Gaming", "slug": "cool_game", "confidence": 0.95}'
                }
            }
        ]
    }

    with patch("meme_sorter.classifier.requests.post", side_effect=[resp_404, resp_200]) as mock_post:
        res = classify_image(tmp_meme_dir / "meme_0.jpg", "prompt", sample_config)

    assert res.error is None
    assert res.category == "Gaming"
    assert res.filename == "cool_game"
    assert mock_post.call_args_list[0].args[0].endswith("/responses")
    assert mock_post.call_args_list[1].args[0].endswith("/chat/completions")


def test_claude_missing_key_is_fatal(tmp_meme_dir, sample_config, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    sample_config.backend = "claude"
    sample_config.claude.api_key = ""
    fake_anthropic = MagicMock()
    with patch.dict("sys.modules", {"anthropic": fake_anthropic}):
        res = classify_image(tmp_meme_dir / "meme_0.jpg", "prompt", sample_config)
    assert res.fatal is True
    assert "No Anthropic API key" in res.error
