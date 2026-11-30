"""Vision model interaction for image classification."""

import base64
import json
import os
from pathlib import Path
import re
import time
from urllib.parse import urlparse

import requests

from meme_sorter.media import encode_image
from meme_sorter.models import AppConfig, ClassificationResult

_EXT_SUFFIXES = (".jpg", ".jpeg", ".png", ".gif", ".mp4", ".webm", ".webp", ".bmp", ".tiff")
_EXTERNAL_ID_PREFIX_RE = re.compile(r"^(?:\[#\d+\])+")


def strip_external_id_prefix(stem: str) -> str:
    """Remove one or more leading [#000123] ID prefixes from a filename stem."""
    return _EXTERNAL_ID_PREFIX_RE.sub("", stem)


def _extract_json(text: str) -> dict | None:
    """Try multiple strategies to extract a JSON object from model output."""
    if not text:
        return None

    # 1. Strip markdown code fences
    if "```" in text:
        parts = text.split("```")
        for part in parts[1::2]:
            inner = part.strip()
            if inner.startswith("json"):
                inner = inner[4:].strip()
            try:
                parsed = json.loads(inner)
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                continue

    # 2. Try direct parse
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    # 3. Scan for embedded JSON objects (handles nested arrays/dicts like reference_candidates)
    decoder = json.JSONDecoder()
    first_dict: dict | None = None
    for match in re.finditer(r"\{", text):
        try:
            obj, _ = decoder.raw_decode(text, match.start())
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            if "category" in obj or "is_meme" in obj:
                return obj
            if first_dict is None:
                first_dict = obj
    if first_dict is not None:
        return first_dict

    # 4. Last-resort plain-text fallback
    text_lower = text.lower()
    is_meme = None
    category = None

    if "is_meme" in text_lower or "is meme" in text_lower:
        if any(x in text_lower for x in ("false", "no", "not a meme")):
            is_meme = False
        elif any(x in text_lower for x in ("true", "yes")):
            is_meme = True

    cat_match = re.search(
        r'["\*]*category["\*]*\s*[:=]\s*["\*]*([^"\n\*,}]+)', text, re.IGNORECASE
    )
    if cat_match:
        category = cat_match.group(1).strip()

    if category:
        out: dict = {"category": category}
        if is_meme is not None:
            out["is_meme"] = is_meme
        return out

    return None


def _sanitize_filename(name: str) -> str | None:
    """Clean up a model-generated filename slug."""
    if not name or not isinstance(name, str):
        return None
    name = strip_external_id_prefix(name.strip())
    for ext in _EXT_SUFFIXES:
        if name.lower().endswith(ext):
            name = name[: -len(ext)]
    name = re.sub(r"[^a-zA-Z0-9_]", "_", name.lower())
    name = re.sub(r"_+", "_", name).strip("_")
    return name[:60] if name else None


def _safe_float(value) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _resolve_category(result: dict, config: AppConfig) -> ClassificationResult:
    """Resolve a parsed JSON result into a ClassificationResult."""
    raw_category = result.get("category")
    category = (
        raw_category.strip()
        if isinstance(raw_category, str) and raw_category.strip()
        else config.default_category
    )
    filename = _sanitize_filename(result.get("slug") or result.get("filename") or "")
    confidence = _safe_float(result.get("confidence"))

    ocr_text = result.get("ocr_text") or []
    if isinstance(ocr_text, str):
        ocr_text = [ocr_text]
    elif isinstance(ocr_text, list):
        ocr_text = [str(item) for item in ocr_text if item is not None]
    else:
        ocr_text = []

    refs = result.get("reference_candidates") or []
    if not isinstance(refs, list):
        refs = []

    visual_summary = result.get("visual_summary")
    if visual_summary is not None and not isinstance(visual_summary, str):
        visual_summary = str(visual_summary)

    ui_platform = result.get("ui_platform")
    if ui_platform is not None and not isinstance(ui_platform, str):
        ui_platform = str(ui_platform)

    # Handle "Not a Meme" as a category or legacy is_meme=False
    not_meme_variants = {"not a meme", "not meme", "none", "n/a"}
    is_meme = category.lower().strip() not in not_meme_variants
    if "is_meme" in result and result["is_meme"] is False:
        is_meme = False

    if not is_meme:
        return ClassificationResult(
            is_meme=False,
            category="Not a Meme",
            filename=filename,
            confidence=confidence,
            visual_summary=visual_summary,
            ui_platform=ui_platform,
            ocr_text=ocr_text,
            reference_candidates=refs,
            raw_result=result,
        )

    # Validate category name (case-insensitive fallback)
    category_names = set(config.categories.keys())
    if category not in category_names:
        cat_lower = {c.lower(): c for c in category_names}
        if category.lower() in cat_lower:
            category = cat_lower[category.lower()]
        else:
            category = config.default_category

    # Reference override: if a high-confidence reference candidate matches
    # a category's reference list, prefer that category (tie-breaking by priority).
    if refs:
        ref_lookup: dict[str, tuple[str, int]] = {}
        for cat_name, cat in config.categories.items():
            for ref_str in cat.references:
                key = ref_str.lower()
                existing = ref_lookup.get(key)
                if existing is None or cat.priority > existing[1]:
                    ref_lookup[key] = (cat_name, cat.priority)

        best_override: str | None = None
        best_rank: tuple[float, int] = (0.0, -1)
        for ref in refs:
            if not isinstance(ref, dict):
                continue
            name = str(ref.get("name") or "").strip().lower()
            score = _safe_float(ref.get("score"))
            if score is None or score <= 0.8 or name not in ref_lookup:
                continue
            target_cat, target_priority = ref_lookup[name]
            rank = (score, target_priority)
            if rank > best_rank:
                best_override = target_cat
                best_rank = rank

        if best_override and best_override != category:
            category = best_override

    return ClassificationResult(
        is_meme=True,
        category=category,
        filename=filename,
        confidence=confidence,
        visual_summary=visual_summary,
        ui_platform=ui_platform,
        ocr_text=ocr_text,
        reference_candidates=refs,
        raw_result=result,
    )


def _detect_b64_media_type(b64: str) -> str:
    """Detect media type from the first few bytes of base64-encoded data."""
    try:
        header = base64.b64decode(b64[:24])
    except Exception:
        return "image/png"
    if header.startswith(b"\x89PNG"):
        return "image/png"
    if header.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if header.startswith(b"GIF8"):
        return "image/gif"
    if header.startswith(b"RIFF") and b"WEBP" in header:
        return "image/webp"
    if header.startswith(b"BM"):
        return "image/bmp"
    return "image/png"


def _classify_ollama(
    image_path: Path,
    prompt: str,
    config: AppConfig,
) -> ClassificationResult:
    """Send an image to Ollama and get a classification result."""
    video_exts = {"." + e for e in config.processing.video_extensions}

    try:
        b64 = encode_image(image_path, video_exts, config.video)
    except Exception as e:
        return ClassificationResult(
            is_meme=True,
            category=config.default_category,
            error=f"Can't read file: {e}",
        )

    endpoint = config.ollama.endpoint.rstrip("/")
    url = f"{endpoint}/api/generate"
    payload = {
        "model": config.ollama.model,
        "prompt": prompt,
        "images": [b64],
        "stream": False,
        "format": "json",
        "options": {
            "temperature": config.ollama.temperature,
            "num_predict": config.ollama.max_tokens,
        },
    }

    for attempt in range(config.ollama.retries + 1):
        try:
            resp = requests.post(url, json=payload, timeout=config.ollama.timeout)
            if resp.status_code == 404:
                return ClassificationResult(
                    is_meme=True,
                    category=config.default_category,
                    error=(
                        f"Ollama model '{config.ollama.model}' not found at {endpoint}. "
                        f"Run: ollama pull {config.ollama.model}"
                    ),
                    fatal=True,
                )
            resp.raise_for_status()
            text = resp.json().get("response", "").strip()

            result = _extract_json(text)
            if result is None:
                if attempt < config.ollama.retries:
                    continue
                return ClassificationResult(
                    is_meme=True,
                    category=config.default_category,
                    error=f"JSON parse failed: {text[:160]}",
                )

            return _resolve_category(result, config)

        except requests.exceptions.ConnectionError:
            return ClassificationResult(
                is_meme=True,
                category=config.default_category,
                error=f"Cannot connect to Ollama at {endpoint}. Is Ollama running?",
                fatal=True,
            )

        except requests.exceptions.Timeout:
            if attempt < config.ollama.retries:
                continue
            return ClassificationResult(
                is_meme=True,
                category=config.default_category,
                error="Timeout waiting for Ollama",
            )

        except Exception as e:
            if attempt < config.ollama.retries:
                time.sleep(1)
                continue
            return ClassificationResult(
                is_meme=True,
                category=config.default_category,
                error=str(e),
            )

    return ClassificationResult(
        is_meme=True,
        category=config.default_category,
        error="Ollama classification failed",
    )


def _classify_claude(
    image_path: Path,
    prompt: str,
    config: AppConfig,
) -> ClassificationResult:
    """Send an image to the Claude API and get a classification result."""
    try:
        import anthropic
    except ImportError:
        return ClassificationResult(
            is_meme=True,
            category=config.default_category,
            error="anthropic package not installed. Run: pip install 'phat-doinks[claude]'",
            fatal=True,
        )

    api_key = config.claude.api_key or os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        return ClassificationResult(
            is_meme=True,
            category=config.default_category,
            error=(
                "No Anthropic API key. Set ANTHROPIC_API_KEY, paste one in the GUI, "
                "or set claude.api_key in config.toml."
            ),
            fatal=True,
        )

    video_exts = {"." + e for e in config.processing.video_extensions}
    try:
        b64 = encode_image(image_path, video_exts, config.video)
    except Exception as e:
        return ClassificationResult(
            is_meme=True,
            category=config.default_category,
            error=f"Can't read file: {e}",
        )

    media_type = _detect_b64_media_type(b64)
    client = anthropic.Anthropic(api_key=api_key)

    for attempt in range(config.claude.retries + 1):
        try:
            message = client.messages.create(
                model=config.claude.model,
                max_tokens=config.claude.max_tokens,
                temperature=config.claude.temperature,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image",
                                "source": {
                                    "type": "base64",
                                    "media_type": media_type,
                                    "data": b64,
                                },
                            },
                            {
                                "type": "text",
                                "text": prompt,
                            },
                        ],
                    }
                ],
            )

            text = message.content[0].text.strip()
            result = _extract_json(text)
            if result is None:
                if attempt < config.claude.retries:
                    continue
                return ClassificationResult(
                    is_meme=True,
                    category=config.default_category,
                    error=f"JSON parse failed: {text[:160]}",
                )

            return _resolve_category(result, config)

        except Exception as e:
            err_str = str(e)
            fatal_codes = (401, 403, 404, 429)
            fatal_phrases = (
                "authentication", "invalid.*api.*key", "permission",
                "insufficient", "credit", "billing", "rate.*limit",
                "exceeded.*quota", "not_found_error",
            )
            is_fatal = (
                (hasattr(e, "status_code") and e.status_code in fatal_codes)
                or any(re.search(p, err_str, re.IGNORECASE) for p in fatal_phrases)
            )
            if is_fatal:
                return ClassificationResult(
                    is_meme=True,
                    category=config.default_category,
                    error=err_str,
                    fatal=True,
                )

            if attempt < config.claude.retries:
                time.sleep(1)
                continue
            return ClassificationResult(
                is_meme=True,
                category=config.default_category,
                error=err_str,
            )

    return ClassificationResult(
        is_meme=True,
        category=config.default_category,
        error="Claude classification failed",
    )


def _is_official_openai_url(base_url: str) -> bool:
    host = (urlparse(base_url).hostname or "").lower()
    return host == "api.openai.com" or host.endswith(".openai.com")


def _is_local_host(base_url: str) -> bool:
    host = (urlparse(base_url).hostname or "").lower()
    return host in ("localhost", "127.0.0.1", "::1", "0.0.0.0")


def _openai_json_schema() -> dict:
    return {
        "name": "meme_sort_result",
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "category": {"type": "string"},
                "slug": {"type": "string"},
                "confidence": {"type": "number"},
                "visual_summary": {"type": "string"},
                "ui_platform": {"type": ["string", "null"]},
                "ocr_text": {
                    "type": "array",
                    "items": {"type": "string"},
                },
                "reference_candidates": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {
                            "name": {"type": "string"},
                            "score": {"type": "number"},
                        },
                        "required": ["name", "score"],
                    },
                },
            },
            "required": [
                "category",
                "slug",
                "confidence",
                "visual_summary",
                "ui_platform",
                "ocr_text",
                "reference_candidates",
            ],
        },
    }


def _extract_responses_text(body: dict) -> str:
    for item in body.get("output", []):
        for content in item.get("content", []):
            if content.get("type") in ("output_text", "text") and content.get("text"):
                return str(content["text"])
    return str(body.get("output_text", ""))


def _extract_chat_completions_text(body: dict) -> str:
    choices = body.get("choices") or []
    if not choices:
        return ""
    content = choices[0].get("message", {}).get("content", "")
    if isinstance(content, list):
        parts = [
            str(part.get("text", ""))
            for part in content
            if isinstance(part, dict) and part.get("text")
        ]
        return "".join(parts)
    return str(content or "")


def _classify_openai(
    image_path: Path,
    prompt: str,
    config: AppConfig,
) -> ClassificationResult:
    """Send an image to OpenAI (or OpenAI-compatible endpoint) and classify it."""
    api_key = config.openai.api_key or os.environ.get("OPENAI_API_KEY", "")
    if not api_key and not _is_local_host(config.openai.base_url):
        return ClassificationResult(
            is_meme=True,
            category=config.default_category,
            error=(
                "No OpenAI API key. Set OPENAI_API_KEY, paste one in the GUI, "
                "or pass --backend ollama / --backend local for local sorting."
            ),
            fatal=True,
        )

    video_exts = {"." + e for e in config.processing.video_extensions}
    try:
        b64 = encode_image(image_path, video_exts, config.video)
    except Exception as e:
        return ClassificationResult(
            is_meme=True,
            category=config.default_category,
            error=f"Can't read file: {e}",
        )

    media_type = _detect_b64_media_type(b64)
    data_url = f"data:{media_type};base64,{b64}"
    schema = _openai_json_schema()

    responses_payload = {
        "model": config.openai.model,
        "input": [
            {
                "role": "user",
                "content": [
                    {"type": "input_text", "text": prompt},
                    {
                        "type": "input_image",
                        "image_url": data_url,
                        "detail": config.openai.image_detail,
                    },
                ],
            }
        ],
        "text": {
            "format": {
                "type": "json_schema",
                "name": schema["name"],
                "schema": schema["schema"],
                "strict": True,
            }
        },
        "max_output_tokens": config.openai.max_tokens,
        "temperature": config.openai.temperature,
    }

    chat_payload = {
        "model": config.openai.model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": data_url,
                            "detail": config.openai.image_detail,
                        },
                    },
                ],
            }
        ],
        "response_format": {"type": "json_object"},
        "max_tokens": config.openai.max_tokens,
        "temperature": config.openai.temperature,
    }

    base_url = config.openai.base_url.rstrip("/")
    responses_url = f"{base_url}/responses"
    chat_url = f"{base_url}/chat/completions"
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    use_chat_fallback = False

    for attempt in range(config.openai.retries + 1):
        try:
            url = chat_url if use_chat_fallback else responses_url
            payload = chat_payload if use_chat_fallback else responses_payload
            resp = requests.post(url, headers=headers, json=payload, timeout=120)

            # OpenAI-compatible servers (OpenRouter, llama.cpp, vLLM, LM Studio)
            # often only expose /chat/completions and return 404 for /responses.
            if (
                resp.status_code == 404
                and not use_chat_fallback
                and not _is_official_openai_url(base_url)
            ):
                use_chat_fallback = True
                resp = requests.post(chat_url, headers=headers, json=chat_payload, timeout=120)

            # Reasoning models sometimes reject explicit temperature; retry once without it.
            if (
                resp.status_code == 400
                and "temperature" in payload
                and "temperature" in resp.text.lower()
            ):
                payload = {k: v for k, v in payload.items() if k != "temperature"}
                resp = requests.post(
                    chat_url if use_chat_fallback else responses_url,
                    headers=headers,
                    json=payload,
                    timeout=120,
                )

            if resp.status_code in (401, 402, 403, 429) or (
                resp.status_code == 404 and _is_official_openai_url(base_url)
            ):
                return ClassificationResult(
                    is_meme=True,
                    category=config.default_category,
                    error=resp.text[:500],
                    fatal=True,
                )

            resp.raise_for_status()
            body = resp.json()
            text = (
                _extract_chat_completions_text(body)
                if use_chat_fallback
                else _extract_responses_text(body)
            )

            result = _extract_json(text)
            if result is None:
                if attempt < config.openai.retries:
                    continue
                return ClassificationResult(
                    is_meme=True,
                    category=config.default_category,
                    error=f"JSON parse failed: {text[:160]}",
                )

            return _resolve_category(result, config)

        except requests.exceptions.ConnectionError:
            return ClassificationResult(
                is_meme=True,
                category=config.default_category,
                error=f"Cannot connect to OpenAI endpoint at {base_url}.",
                fatal=True,
            )

        except Exception as e:
            err_str = str(e)
            fatal_phrases = (
                "authentication", "api key", "quota", "billing", "credit", "rate limit"
            )
            if any(p in err_str.lower() for p in fatal_phrases):
                return ClassificationResult(
                    is_meme=True,
                    category=config.default_category,
                    error=err_str,
                    fatal=True,
                )
            if attempt < config.openai.retries:
                time.sleep(1)
                continue
            return ClassificationResult(
                is_meme=True,
                category=config.default_category,
                error=err_str,
            )

    return ClassificationResult(
        is_meme=True,
        category=config.default_category,
        error="OpenAI classification failed",
    )


def _classify_local_openai(
    image_path: Path,
    prompt: str,
    config: AppConfig,
) -> ClassificationResult:
    """Send an image to a local OpenAI-compatible server (LM Studio, llama.cpp, vLLM, etc.)."""
    base_url = config.local.base_url.strip().rstrip("/")
    model = config.local.model.strip()
    if not model:
        return ClassificationResult(
            is_meme=True,
            category=config.default_category,
            error=(
                "No local model selected. Choose a model from the dropdown, click Detect Local, "
                "or set [local].model in config.toml."
            ),
            fatal=True,
        )

    video_exts = {"." + e for e in config.processing.video_extensions}
    try:
        b64 = encode_image(image_path, video_exts, config.video)
    except Exception as e:
        return ClassificationResult(
            is_meme=True,
            category=config.default_category,
            error=f"Can't read file: {e}",
        )

    media_type = _detect_b64_media_type(b64)
    data_url = f"data:{media_type};base64,{b64}"

    payload = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": data_url,
                            "detail": config.local.image_detail,
                        },
                    },
                ],
            }
        ],
        "response_format": {"type": "json_object"},
        "max_tokens": config.local.max_tokens,
        "temperature": config.local.temperature,
    }

    url = f"{base_url}/chat/completions"
    headers = {"Content-Type": "application/json"}
    if config.local.api_key:
        headers["Authorization"] = f"Bearer {config.local.api_key}"

    for attempt in range(config.local.retries + 1):
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=config.local.timeout)

            # Some local servers (older llama.cpp / KoboldCPP) reject response_format
            if resp.status_code in (400, 422) and "response_format" in payload:
                body_low = resp.text.lower()
                if "response_format" in body_low or "json_object" in body_low:
                    payload = {k: v for k, v in payload.items() if k != "response_format"}
                    resp = requests.post(
                        url, headers=headers, json=payload, timeout=config.local.timeout
                    )

            if resp.status_code in (401, 403):
                return ClassificationResult(
                    is_meme=True,
                    category=config.default_category,
                    error=resp.text[:500],
                    fatal=True,
                )
            if resp.status_code == 404:
                return ClassificationResult(
                    is_meme=True,
                    category=config.default_category,
                    error=f"Model or endpoint not found at {base_url} (model: '{model}').",
                    fatal=True,
                )

            resp.raise_for_status()
            text = _extract_chat_completions_text(resp.json())
            result = _extract_json(text)
            if result is None:
                if attempt < config.local.retries:
                    continue
                return ClassificationResult(
                    is_meme=True,
                    category=config.default_category,
                    error=f"JSON parse failed: {text[:160]}",
                )
            return _resolve_category(result, config)

        except requests.exceptions.ConnectionError:
            return ClassificationResult(
                is_meme=True,
                category=config.default_category,
                error=(
                    f"Cannot connect to local server at {base_url}. "
                    "Is LM Studio / llama-server / vLLM running?"
                ),
                fatal=True,
            )

        except requests.exceptions.Timeout:
            if attempt < config.local.retries:
                continue
            return ClassificationResult(
                is_meme=True,
                category=config.default_category,
                error="Timeout waiting for local server",
            )

        except Exception as e:
            if attempt < config.local.retries:
                time.sleep(1)
                continue
            return ClassificationResult(
                is_meme=True,
                category=config.default_category,
                error=str(e),
            )

    return ClassificationResult(
        is_meme=True,
        category=config.default_category,
        error="Local server classification failed",
    )


def classify_image(
    image_path: Path,
    prompt: str,
    config: AppConfig,
) -> ClassificationResult:
    """Classify an image using the configured backend."""
    if config.backend == "openai":
        return _classify_openai(image_path, prompt, config)
    if config.backend == "claude":
        return _classify_claude(image_path, prompt, config)
    if config.backend == "local":
        return _classify_local_openai(image_path, prompt, config)
    return _classify_ollama(image_path, prompt, config)
