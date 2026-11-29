"""Tests for configuration loading, defaults packaging, and TOML serialization."""

from meme_sorter.config import (
    CATEGORIES_FILENAME,
    CONFIG_FILENAME,
    build_app_config,
    get_state_dir,
    init_meme_dir,
    read_asset_bytes,
    read_default_text,
    save_categories,
    save_config,
)
from meme_sorter.models import Category


def test_packaged_defaults_and_assets_exist():
    cfg_text = read_default_text(CONFIG_FILENAME)
    cat_text = read_default_text(CATEGORIES_FILENAME)
    assert 'backend = "openai"' in cfg_text
    assert "max_tokens = 700" in cfg_text
    assert "default_category" in cat_text
    assert read_asset_bytes("icon.png") is not None
    assert read_asset_bytes("icon.svg") is not None


def test_build_app_config_falls_back_to_packaged_categories(tmp_path):
    """Opening an uninitialized directory still loads default categories."""
    config = build_app_config(tmp_path)
    assert len(config.categories) >= 10
    assert config.default_category in config.categories
    assert config.ollama.max_tokens == 700
    assert config.claude.max_tokens == 700
    assert config.openai.max_tokens == 700


def test_cli_override_backend_before_model_and_endpoint(tmp_path):
    config = build_app_config(
        tmp_path,
        {
            "backend": "ollama",
            "model": "gemma3:4b",
            "endpoint": "http://127.0.0.1:11435",
            "filename_mode": "keep",
        },
    )
    assert config.backend == "ollama"
    assert config.ollama.model == "gemma3:4b"
    assert config.ollama.endpoint == "http://127.0.0.1:11435"
    assert config.openai.model == "gpt-5.4-mini"  # untouched
    assert config.processing.filename_mode == "keep"


def test_save_config_preserves_all_backends_and_hides_session_keys(tmp_path):
    init_meme_dir(tmp_path)
    config = build_app_config(tmp_path)
    config.backend = "openai"
    config.openai.model = "gpt-5.4-mini"
    config.openai.api_key = "sk-transient-session-key"
    config.ollama.model = "qwen2.5vl:7b"
    config.claude.model = "claude-sonnet-4-5"
    config.processing.filename_mode = "slug"

    saved = save_config(tmp_path, config, preserve_stored_keys=True)
    text = saved.read_text(encoding="utf-8")
    assert "sk-transient-session-key" not in text

    reloaded = build_app_config(tmp_path)
    assert reloaded.backend == "openai"
    assert reloaded.openai.model == "gpt-5.4-mini"
    assert reloaded.ollama.model == "qwen2.5vl:7b"
    assert reloaded.claude.model == "claude-sonnet-4-5"
    assert reloaded.processing.filename_mode == "slug"


def test_save_categories_preserves_parent_references_and_special_keys(tmp_path):
    config = build_app_config(tmp_path)
    config.categories = {
        "Gaming": Category(name="Gaming", description="Games", priority=6),
        "FromSoft": Category(
            name="FromSoft",
            description='Dark Souls "Prepare to Die" — Elden Ring',
            priority=10,
            parent="Gaming",
            references=["Dark Souls", "Elden Ring"],
        ),
        "D&D / TTRPG": Category(
            name="D&D / TTRPG",
            description="Tabletop RPG memes",
            priority=5,
        ),
        "Shitpost": Category(name="Shitpost", description="Catch-all", priority=0),
    }

    cat_path = save_categories(tmp_path, config)
    assert cat_path == get_state_dir(tmp_path) / CATEGORIES_FILENAME

    reloaded = build_app_config(tmp_path)
    assert reloaded.categories["FromSoft"].parent == "Gaming"
    assert reloaded.categories["FromSoft"].references == ["Dark Souls", "Elden Ring"]
    assert "—" in reloaded.categories["FromSoft"].description
    assert "D&D / TTRPG" in reloaded.categories
