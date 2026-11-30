"""Data models for meme-sorter."""

from dataclasses import dataclass, field


VALID_BACKENDS = ("openai", "ollama", "local", "claude")
VALID_FILENAME_MODES = ("id_slug", "slug", "keep")


@dataclass
class Category:
    name: str
    description: str = ""
    priority: int = 5
    references: list[str] = field(default_factory=list)
    parent: str | None = None


@dataclass
class OllamaConfig:
    endpoint: str = "http://localhost:11434"
    model: str = "llama3.2-vision"
    timeout: int = 120
    temperature: float = 0.1
    max_tokens: int = 700
    retries: int = 2


@dataclass
class LocalOpenAIConfig:
    """Config for any local OpenAI-compatible server (LM Studio, llama.cpp, vLLM, KoboldCPP)."""

    base_url: str = "http://localhost:1234/v1"
    model: str = ""
    api_key: str = ""
    timeout: int = 120
    temperature: float = 0.1
    max_tokens: int = 700
    retries: int = 2
    image_detail: str = "low"


@dataclass
class ClaudeConfig:
    api_key: str = ""
    model: str = "claude-haiku-4-5-20251001"
    max_tokens: int = 700
    temperature: float = 0.0
    retries: int = 1


@dataclass
class OpenAIConfig:
    api_key: str = ""
    model: str = "gpt-5.4-mini"
    base_url: str = "https://api.openai.com/v1"
    max_tokens: int = 700
    temperature: float = 0.0
    retries: int = 1
    image_detail: str = "low"


@dataclass
class ProcessingConfig:
    workers: int = 3
    save_interval: int = 25
    filename_mode: str = "id_slug"  # "id_slug", "slug", or "keep"
    image_extensions: list[str] = field(
        default_factory=lambda: ["jpg", "jpeg", "png", "gif", "bmp", "tiff", "webp"]
    )
    video_extensions: list[str] = field(
        default_factory=lambda: ["mp4", "webm", "mov", "mkv", "avi"]
    )


@dataclass
class VideoConfig:
    num_frames: int = 4
    thumbnail_size: int = 512


@dataclass
class AppConfig:
    ollama: OllamaConfig = field(default_factory=OllamaConfig)
    local: LocalOpenAIConfig = field(default_factory=LocalOpenAIConfig)
    claude: ClaudeConfig = field(default_factory=ClaudeConfig)
    openai: OpenAIConfig = field(default_factory=OpenAIConfig)
    backend: str = "openai"  # "openai", "ollama", "local", or "claude"
    processing: ProcessingConfig = field(default_factory=ProcessingConfig)
    video: VideoConfig = field(default_factory=VideoConfig)
    default_category: str = "Shitpost"
    non_meme_folder: str = "# Not Memes"
    categories: dict[str, Category] = field(default_factory=dict)
    prompt_preamble: str = ""


@dataclass
class ClassificationResult:
    is_meme: bool
    category: str
    error: str | None = None
    filename: str | None = None
    fatal: bool = False
    confidence: float | None = None
    visual_summary: str | None = None
    ui_platform: str | None = None
    ocr_text: list[str] = field(default_factory=list)
    reference_candidates: list[dict] = field(default_factory=list)
    raw_result: dict = field(default_factory=dict)
