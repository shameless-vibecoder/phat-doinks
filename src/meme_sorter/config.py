"""Configuration loading, initialization, and TOML serialization."""

from importlib import resources
import json
from pathlib import Path
import re
import shutil
import sys
import tomllib

from meme_sorter.models import (
    AppConfig,
    Category,
    ClaudeConfig,
    LocalOpenAIConfig,
    OllamaConfig,
    OpenAIConfig,
    ProcessingConfig,
    VALID_BACKENDS,
    VALID_FILENAME_MODES,
    VideoConfig,
)

STATE_DIR_NAME = ".meme-sorter"
CONFIG_FILENAME = "config.toml"
CATEGORIES_FILENAME = "categories.toml"

_BARE_KEY_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def get_state_dir(meme_dir: Path) -> Path:
    return meme_dir / STATE_DIR_NAME


def _frozen_package_path(*parts: str) -> Path | None:
    """Resolve bundled data path when running inside a PyInstaller frozen binary."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidate = Path(meipass).joinpath("meme_sorter", *parts)
        if candidate.exists():
            return candidate
    return None


def get_defaults_dir() -> Path:
    """Return the packaged defaults directory."""
    frozen = _frozen_package_path("defaults")
    if frozen is not None:
        return frozen
    return Path(__file__).parent / "defaults"


def read_default_text(filename: str) -> str:
    """Read a bundled default TOML file from package resources."""
    frozen = _frozen_package_path("defaults", filename)
    if frozen is not None:
        return frozen.read_text(encoding="utf-8")
    return resources.files("meme_sorter").joinpath("defaults", filename).read_text(encoding="utf-8")


def read_asset_bytes(filename: str) -> bytes | None:
    """Read a bundled asset file from package resources, or None if missing."""
    frozen = _frozen_package_path("assets", filename)
    if frozen is not None:
        return frozen.read_bytes()
    try:
        return resources.files("meme_sorter").joinpath("assets", filename).read_bytes()
    except (FileNotFoundError, OSError):
        return None


def get_backend_model(config: AppConfig) -> str:
    """Return the active model name for the configured backend."""
    if config.backend == "openai":
        return config.openai.model
    if config.backend == "claude":
        return config.claude.model
    if config.backend == "local":
        return config.local.model
    return config.ollama.model


def _normalize_extensions(exts: list[str]) -> list[str]:
    cleaned = []
    for ext in exts:
        norm = str(ext).strip().lstrip(".").lower()
        if norm and norm not in cleaned:
            cleaned.append(norm)
    return cleaned


def _parse_categories_data(data: dict) -> tuple[dict[str, Category], str, str, str]:
    categories: dict[str, Category] = {}
    for name, cat_data in data.get("categories", {}).items():
        if isinstance(cat_data, dict):
            refs = cat_data.get("references", [])
            if isinstance(refs, str):
                refs = [refs]
            elif not isinstance(refs, list):
                refs = []
            categories[name] = Category(
                name=name,
                description=str(cat_data.get("description", "")),
                priority=int(cat_data.get("priority", 5)),
                references=[str(r) for r in refs if str(r).strip()],
                parent=cat_data.get("parent") or None,
            )
        else:
            categories[name] = Category(name=name)

    default_category = str(data.get("default_category", "Shitpost"))
    non_meme_folder = str(data.get("non_meme_folder", "# Not Memes"))
    preamble = str(data.get("prompt_rules", {}).get("preamble", ""))
    return categories, default_category, non_meme_folder, preamble


def load_categories(path: Path) -> tuple[dict[str, Category], str, str, str]:
    """Load categories from a TOML file.

    Returns (categories_dict, default_category, non_meme_folder, preamble).
    """
    with open(path, "rb") as f:
        data = tomllib.load(f)
    return _parse_categories_data(data)


def load_categories_text(text: str) -> tuple[dict[str, Category], str, str, str]:
    """Load categories from a TOML string."""
    return _parse_categories_data(tomllib.loads(text))


def load_config(path: Path) -> dict:
    """Load config.toml and return raw dict."""
    with open(path, "rb") as f:
        return tomllib.load(f)


def init_meme_dir(
    meme_dir: Path,
    cat_file: Path | None = None,
) -> tuple[Path, Path, bool, bool]:
    """Ensure .meme-sorter/config.toml and categories.toml exist.

    Returns (config_path, categories_path, created_config, created_categories).
    """
    state_dir = get_state_dir(meme_dir)
    state_dir.mkdir(parents=True, exist_ok=True)

    config_dest = state_dir / CONFIG_FILENAME
    created_config = False
    if not config_dest.exists():
        config_dest.write_text(read_default_text(CONFIG_FILENAME), encoding="utf-8")
        created_config = True

    cat_dest = state_dir / CATEGORIES_FILENAME
    created_cats = False
    if cat_file is not None:
        shutil.copy2(str(cat_file), str(cat_dest))
        created_cats = True
    elif not cat_dest.exists():
        cat_dest.write_text(read_default_text(CATEGORIES_FILENAME), encoding="utf-8")
        created_cats = True

    return config_dest, cat_dest, created_config, created_cats


def build_app_config(
    meme_dir: Path,
    cli_overrides: dict | None = None,
) -> AppConfig:
    """Build the full app config by merging defaults, local config, and CLI overrides."""
    config = AppConfig()
    state_dir = get_state_dir(meme_dir)

    config_path = state_dir / CONFIG_FILENAME
    if config_path.exists():
        raw = load_config(config_path)

        ollama = raw.get("ollama", {})
        if ollama:
            config.ollama = OllamaConfig(
                endpoint=ollama.get("endpoint", config.ollama.endpoint),
                model=ollama.get("model", config.ollama.model),
                timeout=int(ollama.get("timeout", config.ollama.timeout)),
                temperature=float(ollama.get("temperature", config.ollama.temperature)),
                max_tokens=int(ollama.get("max_tokens", config.ollama.max_tokens)),
                retries=int(ollama.get("retries", config.ollama.retries)),
            )

        local = raw.get("local", {})
        if local:
            config.local = LocalOpenAIConfig(
                base_url=local.get("base_url", config.local.base_url),
                model=local.get("model", config.local.model),
                api_key=local.get("api_key", config.local.api_key),
                timeout=int(local.get("timeout", config.local.timeout)),
                temperature=float(local.get("temperature", config.local.temperature)),
                max_tokens=int(local.get("max_tokens", config.local.max_tokens)),
                retries=int(local.get("retries", config.local.retries)),
                image_detail=local.get("image_detail", config.local.image_detail),
            )

        proc = raw.get("processing", {})
        if proc:
            filename_mode = proc.get("filename_mode", config.processing.filename_mode)
            if filename_mode not in VALID_FILENAME_MODES:
                filename_mode = config.processing.filename_mode
            config.processing = ProcessingConfig(
                workers=int(proc.get("workers", config.processing.workers)),
                save_interval=int(proc.get("save_interval", config.processing.save_interval)),
                filename_mode=filename_mode,
                image_extensions=_normalize_extensions(
                    proc.get("image_extensions", config.processing.image_extensions)
                ),
                video_extensions=_normalize_extensions(
                    proc.get("video_extensions", config.processing.video_extensions)
                ),
            )

        vid = raw.get("video", {})
        if vid:
            config.video = VideoConfig(
                num_frames=int(vid.get("num_frames", config.video.num_frames)),
                thumbnail_size=int(vid.get("thumbnail_size", config.video.thumbnail_size)),
            )

        claude = raw.get("claude", {})
        if claude:
            config.claude = ClaudeConfig(
                api_key=claude.get("api_key", config.claude.api_key),
                model=claude.get("model", config.claude.model),
                max_tokens=int(claude.get("max_tokens", config.claude.max_tokens)),
                temperature=float(claude.get("temperature", config.claude.temperature)),
                retries=int(claude.get("retries", config.claude.retries)),
            )

        openai = raw.get("openai", {})
        if openai:
            config.openai = OpenAIConfig(
                api_key=openai.get("api_key", config.openai.api_key),
                model=openai.get("model", config.openai.model),
                base_url=openai.get("base_url", config.openai.base_url),
                max_tokens=int(openai.get("max_tokens", config.openai.max_tokens)),
                temperature=float(openai.get("temperature", config.openai.temperature)),
                retries=int(openai.get("retries", config.openai.retries)),
                image_detail=openai.get("image_detail", config.openai.image_detail),
            )

        backend = raw.get("backend")
        if backend in VALID_BACKENDS:
            config.backend = backend

    # Load categories from local dir, falling back to bundled package defaults
    cat_path = state_dir / CATEGORIES_FILENAME
    if cat_path.exists():
        categories, default_cat, non_meme, preamble = load_categories(cat_path)
    else:
        categories, default_cat, non_meme, preamble = load_categories_text(
            read_default_text(CATEGORIES_FILENAME)
        )
    config.categories = categories
    config.default_category = default_cat
    config.non_meme_folder = non_meme
    config.prompt_preamble = preamble

    # Apply CLI overrides (backend FIRST so model/endpoint route to the chosen backend)
    if cli_overrides:
        backend_override = cli_overrides.get("backend")
        if backend_override in VALID_BACKENDS:
            config.backend = backend_override

        model_override = cli_overrides.get("model")
        if model_override:
            if config.backend == "openai":
                config.openai.model = model_override
            elif config.backend == "claude":
                config.claude.model = model_override
            elif config.backend == "local":
                config.local.model = model_override
            else:
                config.ollama.model = model_override

        endpoint_override = cli_overrides.get("endpoint")
        if endpoint_override:
            if config.backend == "openai":
                config.openai.base_url = endpoint_override
            elif config.backend == "local":
                config.local.base_url = endpoint_override
            else:
                config.ollama.endpoint = endpoint_override

        workers_override = cli_overrides.get("workers")
        if workers_override:
            config.processing.workers = int(workers_override)

        filename_mode_override = cli_overrides.get("filename_mode")
        if filename_mode_override in VALID_FILENAME_MODES:
            config.processing.filename_mode = filename_mode_override

    return config


def _toml_key(name: str) -> str:
    """Format a TOML table/key segment safely."""
    if _BARE_KEY_RE.fullmatch(name):
        return name
    return json.dumps(name, ensure_ascii=False)


def _toml_str(value: str) -> str:
    """Format a single-line TOML string safely."""
    return json.dumps(value, ensure_ascii=False)


def _toml_multiline(value: str) -> str:
    """Format a multiline TOML string safely."""
    if '"""' not in value and "\\" not in value and not value.endswith('"'):
        return f'"""\n{value}\n"""'
    return _toml_str(value)


def _toml_str_list(values: list[str]) -> str:
    return "[" + ", ".join(_toml_str(v) for v in values) + "]"


def save_config(
    meme_dir: Path,
    config: AppConfig,
    *,
    preserve_stored_keys: bool = True,
) -> Path:
    """Serialize AppConfig to .meme-sorter/config.toml (UTF-8), preserving all backends.

    When preserve_stored_keys is True (default), API keys pasted transiently into the GUI
    are NOT written to disk; any api_key already saved in config.toml on disk is preserved.
    """
    state_dir = get_state_dir(meme_dir)
    state_dir.mkdir(parents=True, exist_ok=True)
    config_path = state_dir / CONFIG_FILENAME

    stored_openai_key = ""
    stored_claude_key = ""
    stored_local_key = ""
    if preserve_stored_keys and config_path.exists():
        try:
            existing = load_config(config_path)
            stored_openai_key = str(existing.get("openai", {}).get("api_key", ""))
            stored_claude_key = str(existing.get("claude", {}).get("api_key", ""))
            stored_local_key = str(existing.get("local", {}).get("api_key", ""))
        except Exception:
            pass

    openai_key = stored_openai_key if preserve_stored_keys else config.openai.api_key
    claude_key = stored_claude_key if preserve_stored_keys else config.claude.api_key
    local_key = stored_local_key if preserve_stored_keys else config.local.api_key

    lines = [
        f"backend = {_toml_str(config.backend)}",
        "",
        "[openai]",
    ]
    if openai_key:
        lines.append(f"api_key = {_toml_str(openai_key)}")
    lines.extend([
        f"model = {_toml_str(config.openai.model)}",
        f"base_url = {_toml_str(config.openai.base_url)}",
        f"max_tokens = {config.openai.max_tokens}",
        f"temperature = {config.openai.temperature}",
        f"retries = {config.openai.retries}",
        f"image_detail = {_toml_str(config.openai.image_detail)}",
        "",
        "[ollama]",
        f"endpoint = {_toml_str(config.ollama.endpoint)}",
        f"model = {_toml_str(config.ollama.model)}",
        f"timeout = {config.ollama.timeout}",
        f"temperature = {config.ollama.temperature}",
        f"max_tokens = {config.ollama.max_tokens}",
        f"retries = {config.ollama.retries}",
        "",
        "[local]",
    ])
    if local_key:
        lines.append(f"api_key = {_toml_str(local_key)}")
    lines.extend([
        f"base_url = {_toml_str(config.local.base_url)}",
        f"model = {_toml_str(config.local.model)}",
        f"timeout = {config.local.timeout}",
        f"temperature = {config.local.temperature}",
        f"max_tokens = {config.local.max_tokens}",
        f"retries = {config.local.retries}",
        f"image_detail = {_toml_str(config.local.image_detail)}",
        "",
        "[claude]",
    ])
    if claude_key:
        lines.append(f"api_key = {_toml_str(claude_key)}")
    lines.extend([
        f"model = {_toml_str(config.claude.model)}",
        f"max_tokens = {config.claude.max_tokens}",
        f"temperature = {config.claude.temperature}",
        f"retries = {config.claude.retries}",
        "",
        "[processing]",
        f"workers = {config.processing.workers}",
        f"save_interval = {config.processing.save_interval}",
        f"filename_mode = {_toml_str(config.processing.filename_mode)}",
        f"image_extensions = {_toml_str_list(_normalize_extensions(config.processing.image_extensions))}",
        f"video_extensions = {_toml_str_list(_normalize_extensions(config.processing.video_extensions))}",
        "",
        "[video]",
        f"num_frames = {config.video.num_frames}",
        f"thumbnail_size = {config.video.thumbnail_size}",
        "",
    ])

    config_path.write_text("\n".join(lines), encoding="utf-8")
    return config_path


def save_categories(meme_dir: Path, config: AppConfig) -> Path:
    """Serialize categories and prompt rules to .meme-sorter/categories.toml (UTF-8)."""
    state_dir = get_state_dir(meme_dir)
    state_dir.mkdir(parents=True, exist_ok=True)
    cat_path = state_dir / CATEGORIES_FILENAME

    lines = [
        f"default_category = {_toml_str(config.default_category)}",
        f"non_meme_folder = {_toml_str(config.non_meme_folder)}",
        "",
    ]

    if config.prompt_preamble:
        lines.append("[prompt_rules]")
        lines.append(f"preamble = {_toml_multiline(config.prompt_preamble.strip())}")
        lines.append("")

    for name, cat in sorted(config.categories.items(), key=lambda x: (-x[1].priority, x[0])):
        lines.append(f"[categories.{_toml_key(name)}]")
        lines.append(f"description = {_toml_str(cat.description)}")
        lines.append(f"priority = {cat.priority}")
        if cat.parent:
            lines.append(f"parent = {_toml_str(cat.parent)}")
        if cat.references:
            lines.append(f"references = {_toml_str_list(cat.references)}")
        lines.append("")

    cat_path.write_text("\n".join(lines), encoding="utf-8")
    return cat_path
