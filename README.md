# Phat Doinks

> **VIBE CODED PROTOTYPE. I MAKE NO GUARANTEES. FUCK YOU.**

Sort your meme collection using AI vision models, with stable meme IDs, review mode, and full undo.

Phat Doinks uses **OpenAI**, local **[Ollama](https://ollama.com)**, any **local OpenAI-compatible server** (LM Studio, llama.cpp / `llama-server`, vLLM, KoboldCPP), or **Claude** to classify images and videos into categories you define, optionally rename them with descriptive slugs/IDs, and track everything in local SQLite databases.

## Download (No Python Needed)

Grab the standalone binary for your OS from the **[Latest GitHub Release](https://github.com/shameless-vibecoder/phat-doinks/releases/latest)**:

- **Linux:** `PhatDoinks-x86_64.AppImage` — `chmod +x PhatDoinks-x86_64.AppImage`, then double-click to open the GUI (or run `./PhatDoinks-x86_64.AppImage sort ~/memes` in a terminal)
- **Windows:** `PhatDoinks-windows-x86_64.exe` — double-click to launch the GUI
- **macOS (Apple Silicon):** `PhatDoinks-macos-arm64.zip` — unzip and open `Phat Doinks.app`

All standalone builds bundle the GUI, auto-detection for local model servers, and all four backends (OpenAI, Ollama, Local Server, Claude).

## Requirements

- **Standalone binary / AppImage:** no Python needed — just one vision backend below (and optional `ffmpeg` on `PATH` for videos)
- **Installing from source:** **Python 3.11+**
- One vision backend:
  - **OpenAI API key** (`OPENAI_API_KEY`) — fastest and works without a GPU (default)
  - **[Ollama](https://ollama.com)** running locally with any vision model (e.g. `ollama pull llama3.2-vision`, `gemma3:12b`, `qwen2.5vl:7b`) — free & fully local
  - **Local Server** — **LM Studio** (`:1234/v1`), **llama.cpp / `llama-server`** (`:8080/v1`), **vLLM** (`:8000/v1`), **KoboldCPP** (`:5001/v1`), or any LAN OpenAI-compatible `/v1` server (no API key required)
  - **Anthropic API key** (`ANTHROPIC_API_KEY`) — bundled in releases, or install `[claude]` extra from source
- **Optional:** **[ffmpeg](https://ffmpeg.org/)** (`ffmpeg` + `ffprobe` on `PATH`) if your folder contains videos (`.mp4`, `.webm`, `.mov`, etc.)

### Local GPU Notes (Ollama)

- `llama3.2-vision` (11B) works well and needs ~11 GB VRAM (splits across GPU/CPU automatically if you have less)
- `gemma3:4b` fits in 8 GB VRAM, though accuracy drops if you define too many categories
- `qwen2.5vl` support varies by Ollama build — test with `--dry-run --limit 10` first

## Install from Source (Python)

CLI only:

```bash
pip install git+https://github.com/shameless-vibecoder/phat-doinks.git
```

With the GUI (recommended):

```bash
pip install "phat-doinks[gui] @ git+https://github.com/shameless-vibecoder/phat-doinks.git"
```

With GUI + Claude support:

```bash
pip install "phat-doinks[gui,claude] @ git+https://github.com/shameless-vibecoder/phat-doinks.git"
```

Or clone and install locally:

```bash
git clone https://github.com/shameless-vibecoder/phat-doinks.git
cd phat-doinks
pip install -e ".[gui]"
```

## Quick Start

### Option A: GUI (easiest)

```bash
phat-doinks gui ~/memes
```

Opening (or dropping) any folder in the GUI automatically creates `.meme-sorter/config.toml` and `.meme-sorter/categories.toml` if missing. Click **Detect Local** to auto-find your Ollama / LM Studio / llama.cpp / vLLM server and pick a specific local model from the dropdown (or choose **OpenAI** / **Claude** and paste an API key). Check **Dry run** with a small **Limit** (e.g. `10`) to preview first, then click **Start**.

### Option B: CLI

```bash
# 1. Initialize default config & categories in your meme folder
phat-doinks init ~/memes

# 2. Configure a backend:
#    Hosted OpenAI:
export OPENAI_API_KEY=...
#    Or local Ollama (no API key needed):
#    ollama pull llama3.2-vision

# 3. Preview on a small batch first (dry run touches zero files or DB state)
phat-doinks sort ~/memes --dry-run --limit 20
#    (or with Ollama: phat-doinks sort ~/memes --backend ollama --dry-run --limit 20)

# 4. Sort for real
phat-doinks sort ~/memes
```

## CLI Commands

| Command | Description |
|---------|-------------|
| `phat-doinks init [PATH]` | Initialize a meme directory with default config and categories |
| `phat-doinks sort [PATH]` | Classify and move unsorted files in the root folder into category folders |
| `phat-doinks recheck [PATH]` | Re-classify files already inside category folders |
| `phat-doinks status [PATH]` | Show file counts per category (including nested folders) |
| `phat-doinks undo [PATH]` | Revert the last run and restore original filenames & paths |
| `phat-doinks config [PATH]` | Show or edit (`--edit`) configuration |
| `phat-doinks models` | Detect running local AI servers (Ollama, LM Studio, llama.cpp, vLLM) and list models |
| `phat-doinks gui [PATH]` | Launch the graphical interface |
| `phat-doinks stage [PATH]` | Optional: move/copy a random sample from `# Dump/` into the meme root |
| `phat-doinks tag [PATH] ID TAGS...` | Attach manual tags to a meme by stable ID (e.g. `[#000123]` or `123`) |

### Useful Flags

```bash
# Preview without moving files or writing DB state
phat-doinks sort ~/memes --dry-run --limit 20

# Switch backend or pick a specific local/cloud model on the fly
phat-doinks models
phat-doinks sort ~/memes --backend ollama --model gemma3:12b
phat-doinks sort ~/memes --backend local --endpoint http://localhost:1234/v1 --model qwen2.5-vl-7b
phat-doinks sort ~/memes --backend openai --model gpt-5.4-mini
phat-doinks sort ~/memes --backend claude

# Keep original filenames instead of renaming to [#000001]slug.ext
phat-doinks sort ~/memes --filename-mode keep

# Resume an interrupted run
phat-doinks sort ~/memes --resume

# Recheck only one category folder
phat-doinks recheck ~/memes --folder Gaming

# Preview or execute undo (restores exact original filenames)
phat-doinks undo ~/memes --dry-run
phat-doinks undo ~/memes
```

## Configuration

After `init` (or opening a folder in the GUI), your meme directory gets a `.meme-sorter/` folder with `config.toml`, `categories.toml`, and local SQLite databases (`state.db`, `library.db`).

### `config.toml`

```toml
# Vision backend: "openai", "ollama", "local", or "claude"
backend = "openai"

[openai]
model = "gpt-5.4-mini"
base_url = "https://api.openai.com/v1"
max_tokens = 700
temperature = 0.0
retries = 1
image_detail = "low"

[ollama]
endpoint = "http://localhost:11434"
model = "llama3.2-vision"
timeout = 120
temperature = 0.1
max_tokens = 700
retries = 2

[local]
base_url = "http://localhost:1234/v1"
model = ""
timeout = 120
temperature = 0.1
max_tokens = 700
retries = 2
image_detail = "low"

[claude]
model = "claude-haiku-4-5-20251001"
max_tokens = 700
temperature = 0.0
retries = 1

[processing]
workers = 3
save_interval = 25
# "id_slug" -> [#000001]cat_holding_beer.jpg
# "slug"    -> cat_holding_beer.jpg
# "keep"    -> keep original filename
filename_mode = "id_slug"
image_extensions = ["jpg", "jpeg", "png", "gif", "bmp", "tiff", "webp"]
video_extensions = ["mp4", "webm", "mov", "mkv", "avi"]

[video]
num_frames = 4
thumbnail_size = 512
```

For OpenAI-compatible servers (OpenRouter, LM Studio, llama.cpp, vLLM), set `[openai].base_url` to that server's `/v1` URL — Phat Doinks automatically falls back to `/chat/completions` if `/responses` isn't supported.

### `categories.toml`

Define your own categories — each gets a name, description (shown directly to the vision model), priority, and optional `parent` nesting or `references` overrides:

```toml
default_category = "Shitpost"
non_meme_folder = "# Not Memes"

[prompt_rules]
preamble = """
Your custom instructions for the model go here.
"""

[categories.Gaming]
description = "Video game memes, game screenshots, and gaming culture."
priority = 6

# Optional nested folder (creates Gaming/FromSoft/) with reference overrides:
[categories.FromSoft]
description = "Dark Souls, Elden Ring, Bloodborne, Sekiro, and Armored Core memes."
priority = 10
parent = "Gaming"
references = ["FromSoft", "Dark Souls", "Elden Ring", "Bloodborne"]

[categories.NSFW]
description = "Explicit sexual imagery or nudity. Judge by visual content only."
priority = 100
```

Higher `priority` numbers appear earlier in the prompt. `default_category` is the catch-all fallback, and non-memes (wallpapers, plain photos, utility screenshots) go into `non_meme_folder`.

## Safety & How It Works

1. Scans unsorted media files in the root of your meme folder
2. Encodes each image (converting BMP/TIFF/GIF as needed, downscaling large files, and stitching video frames via `ffmpeg`)
3. Sends it to your chosen vision backend with a prompt built from `categories.toml`
4. Moves matched files into their category folder (respecting `filename_mode` and never overwriting existing files)
5. **Errors never move files:** if an image fails to read or classify, it stays untouched in place; setup/auth errors (missing API key, Ollama not running, missing model, 401/429) stop the run immediately
6. **Dry runs are side-effect-free:** `--dry-run` creates no folders, moves no files, and writes no database state
7. **Undo restores original filenames and paths:** `phat-doinks undo` (or **Undo Last Run** in the GUI) reverts moves back to their exact source paths and updates `library.db`

## The GUI

- Drag-and-drop folder loading, live unsorted/sorted counts, and quick **Open Folder** shortcut
- **Model & Backend panel** with one-click **Detect Local** (scans Ollama, LM Studio, llama.cpp, vLLM, KoboldCPP) and an editable model picker for every backend — pick any specific local or cloud model directly from the main window
- Configurable local/LAN server URL presets + async connection status badge (never freezes the UI)
- Masked session-only API key input with Show/Hide toggle (never written to `config.toml`)
- Live image/GIF preview, category count table (with nested folder support), progress bar, and activity log
- **Review** dialog with keyboard shortcuts (`←`/`→`, `Enter`, `Esc`), video playback, and persistent manual overrides
- **Categories** editor (including parent folders and reference overrides) and 7-tab **Settings** dialog

## Building Standalone Binaries Locally

```bash
pip install -e ".[gui,claude]" pyinstaller

# Linux AppImage -> dist/PhatDoinks-x86_64.AppImage
bash packaging/build-appimage.sh

# Single-file binary (Linux or Windows)
PHAT_DOINKS_MODE=onefile pyinstaller --noconfirm --clean packaging/phat-doinks.spec
```

## Contributors

- **[shameless-vibecoder](https://github.com/shameless-vibecoder)** — creator & maintainer
- **Gemini (Google Antigravity)** — v1.1–v1.2 overhaul, UI/local model discovery, packaging, and test suite

## License

MIT
