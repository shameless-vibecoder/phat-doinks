"""Discovery and model listing for local AI servers (Ollama, LM Studio, llama.cpp, vLLM)."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
import requests

# Common vision-capable model name hints (used only for sorting & UI badges, never blocks selection)
_VISION_HINTS = (
    "vision",
    "-vl",
    "_vl",
    "vl:",
    "vl-",
    "llava",
    "bakllava",
    "moondream",
    "minicpm-v",
    "minicpm_v",
    "internvl",
    "cogvlm",
    "pixtral",
    "gemma3",
    "gemma-3",
    "gemma4",
    "gemma-4",
    "qwen2-vl",
    "qwen2.5vl",
    "qwen2.5-vl",
    "qwen3-vl",
    "qwen3vl",
    "qwen3.5",
    "qwen3.6",
    "llama4",
    "llama-4",
    "mistral-small3.1",
    "mistral-small-3.1",
    "smolvlm",
    "paligemma",
    "florence",
    "molmo",
    "phi-3.5-vision",
    "phi-4-multimodal",
)

# Common local OpenAI-compatible server presets (label, base_url)
LOCAL_SERVER_PRESETS: list[tuple[str, str]] = [
    ("LM Studio", "http://localhost:1234/v1"),
    ("llama.cpp / llama-server", "http://localhost:8080/v1"),
    ("vLLM", "http://localhost:8000/v1"),
    ("Ollama (OpenAI API)", "http://localhost:11434/v1"),
    ("KoboldCPP", "http://localhost:5001/v1"),
]

# Cloud vision model suggestions for editable GUI dropdowns
OPENAI_MODEL_SUGGESTIONS: list[str] = [
    "gpt-5.4-mini",
    "gpt-5-mini",
    "gpt-4.1-mini",
    "gpt-4o-mini",
    "gpt-4o",
]

CLAUDE_MODEL_SUGGESTIONS: list[str] = [
    "claude-haiku-4-5-20251001",
    "claude-sonnet-4-5",
    "claude-sonnet-4-6",
]


@dataclass
class DiscoveredModel:
    id: str
    size_bytes: int | None = None
    likely_vision: bool = False

    def display_label(self) -> str:
        parts = [self.id]
        if self.size_bytes and self.size_bytes > 0:
            gb = self.size_bytes / (1024**3)
            if gb >= 1.0:
                parts.append(f"{gb:.1f} GB")
            else:
                mb = self.size_bytes / (1024**2)
                parts.append(f"{mb:.0f} MB")
        if self.likely_vision:
            parts.append("vision")
        if len(parts) == 1:
            return parts[0]
        return f"{parts[0]}  ({' · '.join(parts[1:])})"


@dataclass
class DiscoveredServer:
    backend: str  # "ollama" or "local"
    name: str
    endpoint: str
    models: list[DiscoveredModel] = field(default_factory=list)
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


def is_likely_vision_model(model_id: str) -> bool:
    """Return True if a model name strongly suggests vision/multimodal capability."""
    low = model_id.lower()
    return any(hint in low for hint in _VISION_HINTS)


def _sort_models(models: list[DiscoveredModel]) -> list[DiscoveredModel]:
    return sorted(models, key=lambda m: (not m.likely_vision, m.id.lower()))


def probe_ollama(endpoint: str = "http://localhost:11434", timeout: float = 2.0) -> DiscoveredServer:
    """Query an Ollama server's /api/tags endpoint for installed models."""
    clean = endpoint.strip().rstrip("/")
    try:
        resp = requests.get(f"{clean}/api/tags", timeout=timeout)
        resp.raise_for_status()
        raw_models = resp.json().get("models", [])
        models: list[DiscoveredModel] = []
        for m in raw_models:
            if not isinstance(m, dict):
                continue
            name = str(m.get("name") or "").strip()
            if not name:
                continue
            size = m.get("size")
            size_int = int(size) if isinstance(size, (int, float)) else None
            # Check both name and Ollama family metadata if available
            details = m.get("details") or {}
            families = " ".join(str(f) for f in (details.get("families") or []))
            vision = is_likely_vision_model(name) or is_likely_vision_model(families)
            models.append(DiscoveredModel(id=name, size_bytes=size_int, likely_vision=vision))
        return DiscoveredServer(
            backend="ollama",
            name="Ollama",
            endpoint=clean,
            models=_sort_models(models),
        )
    except Exception as e:
        return DiscoveredServer(
            backend="ollama",
            name="Ollama",
            endpoint=clean,
            error=str(e),
        )


def probe_openai_compatible(
    base_url: str,
    name: str = "Local Server",
    api_key: str = "",
    timeout: float = 2.0,
) -> DiscoveredServer:
    """Query an OpenAI-compatible server's /models endpoint (LM Studio, llama.cpp, vLLM, etc.)."""
    clean = base_url.strip().rstrip("/")
    headers = {}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        resp = requests.get(f"{clean}/models", headers=headers, timeout=timeout)
        resp.raise_for_status()
        body = resp.json()
        raw_list = body.get("data", []) if isinstance(body, dict) else []
        models: list[DiscoveredModel] = []
        for item in raw_list:
            if not isinstance(item, dict):
                continue
            model_id = str(item.get("id") or "").strip()
            if not model_id:
                continue
            models.append(
                DiscoveredModel(
                    id=model_id,
                    likely_vision=is_likely_vision_model(model_id),
                )
            )
        return DiscoveredServer(
            backend="local",
            name=name,
            endpoint=clean,
            models=_sort_models(models),
        )
    except Exception as e:
        return DiscoveredServer(
            backend="local",
            name=name,
            endpoint=clean,
            error=str(e),
        )


def detect_local_servers(
    ollama_endpoint: str = "http://localhost:11434",
    local_base_url: str | None = None,
    timeout: float = 1.2,
) -> list[DiscoveredServer]:
    """Probe common local inference endpoints in parallel and return all reachable servers."""
    targets: list[tuple[str, str, str]] = [
        ("ollama", "Ollama", ollama_endpoint.strip().rstrip("/")),
    ]
    seen_urls: set[str] = {ollama_endpoint.strip().rstrip("/")}

    # Include user's configured local URL first if custom
    if local_base_url:
        norm = local_base_url.strip().rstrip("/")
        if norm and norm not in seen_urls:
            targets.append(("local", "Configured Local Server", norm))
            seen_urls.add(norm)

    # Probe LM Studio, llama.cpp, vLLM, KoboldCPP (skip Ollama /v1 duplicate if native Ollama checked)
    for label, url in LOCAL_SERVER_PRESETS:
        norm = url.rstrip("/")
        if norm.endswith(":11434/v1") or norm in seen_urls:
            continue
        targets.append(("local", label, norm))
        seen_urls.add(norm)

    found: list[DiscoveredServer] = []

    def _run(target: tuple[str, str, str]) -> DiscoveredServer:
        kind, label, url = target
        if kind == "ollama":
            return probe_ollama(url, timeout=timeout)
        return probe_openai_compatible(url, name=label, timeout=timeout)

    with ThreadPoolExecutor(max_workers=len(targets)) as pool:
        futures = [pool.submit(_run, t) for t in targets]
        for future in as_completed(futures):
            srv = future.result()
            if srv.ok:
                found.append(srv)

    # Prefer servers that actually have models loaded, then Ollama first
    found.sort(key=lambda s: (len(s.models) == 0, s.backend != "ollama", s.name.lower()))
    return found


def pick_best_model(models: list[DiscoveredModel], current: str = "") -> str:
    """Choose the best default model from a discovered list (keep current if present, else top vision)."""
    ids = [m.id for m in models]
    if current and current in ids:
        return current
    for m in models:
        if m.likely_vision:
            return m.id
    return ids[0] if ids else current
