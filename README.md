# Phat Doinks

> **VIBE CODED PROTOTYPE. I MAKE NO GUARANTEES. FUCK YOU.**

Sort your meme folder automatically using local or cloud AI vision models — with live preview, custom categories, review mode, and full undo.

---

## Download & Quick Start (No Python Needed)

Grab the standalone build for your OS from **[Releases](https://github.com/shameless-vibecoder/phat-doinks/releases/latest)**:

| OS | File | Run |
|---|---|---|
| **Linux (x86_64)** | `PhatDoinks-x86_64.AppImage` | `chmod +x PhatDoinks-x86_64.AppImage` and double-click (or pass CLI args in a terminal) |
| **Windows (x86_64)** | `PhatDoinks-windows-x86_64.exe` | Double-click to open the GUI |
| **macOS (Apple Silicon)** | `PhatDoinks-macos-arm64.zip` | Unzip and open `Phat Doinks.app` |

### First Run (4 steps)

1. **Load your folder** — click **Browse Folder...** or drag-and-drop your meme folder onto the window. Default config files are created automatically in `.meme-sorter/`.
2. **Pick a model** —
   - **Running locally?** Click **Detect Local** to find Ollama, LM Studio, `llama-server`, vLLM, or KoboldCPP automatically, then pick any specific vision model from the **Model** dropdown.
   - **Using an API?** Choose **OpenAI (API)** or **Claude (API)**, pick a model, and paste your API key (held in memory for the session only — never saved to disk).
3. **Preview safely** — check **Dry run**, set **Limit** to `10` or `20`, and click **Start**. Dry runs touch zero files and write nothing to disk.
4. **Sort for real** — uncheck **Dry run**, edit categories if you want (**Categories** button), and hit **Start**. Use **Review** afterward to check low-confidence calls, or **Undo** to restore original paths and filenames.

> **Sorting videos too?** Install [ffmpeg](https://ffmpeg.org/) (`ffmpeg` + `ffprobe` on `PATH`). Images (`.jpg`, `.png`, `.gif`, `.webp`, `.bmp`, `.tiff`) work with zero extra tools.

---

## Supported Backends

| Backend | Works With | Auth | Notes |
|---|---|---|---|
| **Ollama (Local)** | [Ollama](https://ollama.com) (`http://localhost:11434` or LAN) | None | Auto-lists pulled models with size & vision hints |
| **Local Server** | LM Studio (`:1234/v1`), `llama-server` (`:8080/v1`), vLLM (`:8000/v1`), KoboldCPP (`:5001/v1`), or custom `/v1` URL | None (optional) | Queries `/v1/models` and uses `/chat/completions` |
| **OpenAI (API)** | OpenAI (`gpt-5.4-mini`, `gpt-4o-mini`, etc.) or hosted `/v1` APIs like OpenRouter | `OPENAI_API_KEY` | Fastest option; no local GPU needed |
| **Claude (API)** | Anthropic (`claude-haiku-4-5-20251001`, Sonnet, etc.) | `ANTHROPIC_API_KEY` | Bundled in standalone builds (`[claude]` extra from source) |

**Local vision model tips:** `qwen2.5vl:7b`, `gemma3:12b`, and `llama3.2-vision` (11B) are solid starting points; `gemma3:4b` works on 6–8 GB GPUs if you keep your category list concise (~10–15 folders).

---

## Safety & Highlights

- **Errors never move files:** if a file fails to read or classify, it stays untouched where it is. Auth/connection failures stop the run immediately instead of trashing your folder.
- **Side-effect-free dry runs:** preview categories before moving a single file or creating folders.
- **Real undo:** **Undo** / `phat-doinks undo` moves files back to their exact original paths and filenames and reverts `library.db`.
- **Flexible file naming:** choose in **Settings → Processing** (or `--filename-mode`):
  - `id_slug` — `[#000001]cat_holding_beer.jpg` (stable ID + AI slug)
  - `slug` — `cat_holding_beer.jpg` (AI slug only)
  - `keep` — leave original filenames untouched
- **Review mode:** inspect low-confidence or reference-overridden memes with keyboard shortcuts (`←`/`→` navigate, `Enter` keep/reassign, `Esc` close). Manual reassignments are saved as overrides for future rechecks.
- **Custom & nested categories:** edit categories, descriptions, priorities, optional `parent` subfolders (e.g. `Gaming/FromSoft`), and reference overrides in the GUI or `.meme-sorter/categories.toml`.

---

## Configuration

Opening a folder creates a `.meme-sorter/` directory inside it containing `config.toml`, `categories.toml`, and SQLite state (`state.db`, `library.db`).

<details>
<summary><strong>Example <code>categories.toml</code></strong></summary>

```toml
default_category = "Shitpost"
non_meme_folder = "# Not Memes"

[prompt_rules]
preamble = """
Look at this image and categorize it for a personal meme archive.
Pick the most specific category available. Use Shitpost only as a last resort.
"""

[categories.Gaming]
description = "Video game memes, game screenshots, and gaming culture."
priority = 6

# Optional nested subfolder (creates Gaming/FromSoft/) with high-confidence reference overrides:
[categories.FromSoft]
description = "Dark Souls, Elden Ring, Bloodborne, Sekiro, and Armored Core memes."
priority = 10
parent = "Gaming"
references = ["FromSoft", "Dark Souls", "Elden Ring", "Bloodborne"]

[categories.NSFW]
description = "The image itself contains explicit sexual imagery or nudity. Judge by visual content only."
priority = 100
```

Higher `priority` numbers appear earlier in the prompt. Plain photos, wallpapers, and informational screenshots go into `non_meme_folder`.

</details>

<details>
<summary><strong>Example <code>config.toml</code></strong></summary>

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
filename_mode = "id_slug"  # "id_slug", "slug", or "keep"
image_extensions = ["jpg", "jpeg", "png", "gif", "bmp", "tiff", "webp"]
video_extensions = ["mp4", "webm", "mov", "mkv", "avi"]

[video]
num_frames = 4
thumbnail_size = 512
```

</details>

---

## CLI Usage

Both the Linux AppImage (`./PhatDoinks-x86_64.AppImage <command>`) and Python install (`phat-doinks <command>`) support the full CLI:

```bash
# Detect local servers & list available models
phat-doinks models

# Initialize a folder and preview 20 files
phat-doinks init ~/memes
phat-doinks sort ~/memes --backend ollama --model gemma3:12b --dry-run --limit 20
phat-doinks sort ~/memes --backend local --endpoint http://localhost:1234/v1 --model qwen2.5-vl-7b --dry-run

# Sort for real (optionally keeping original filenames)
phat-doinks sort ~/memes --filename-mode keep

# Other commands
phat-doinks recheck ~/memes --folder Gaming   # re-classify one folder (or omit --folder for all)
phat-doinks status ~/memes                    # file counts per category
phat-doinks undo ~/memes                      # restore original paths & filenames (--dry-run to preview)
phat-doinks config ~/memes                    # inspect config (--edit to open in $EDITOR)
phat-doinks tag ~/memes 123 FromSoft          # attach manual tags by stable ID ([#000123] or 123)
phat-doinks stage ~/memes --count 20          # optional: pull a random sample out of "# Dump/"
phat-doinks gui ~/memes                       # launch the GUI
```

---

## Install from Source / Build Locally

Requires **Python 3.11+**.

```bash
# GUI + CLI (recommended)
pip install "phat-doinks[gui] @ git+https://github.com/shameless-vibecoder/phat-doinks.git"

# CLI only
pip install git+https://github.com/shameless-vibecoder/phat-doinks.git

# Add Claude SDK if using Anthropic from source
pip install "phat-doinks[gui,claude] @ git+https://github.com/shameless-vibecoder/phat-doinks.git"
```

<details>
<summary><strong>Local dev & standalone binary builds</strong></summary>

```bash
git clone https://github.com/shameless-vibecoder/phat-doinks.git
cd phat-doinks
pip install -e ".[gui,claude,dev]" pyinstaller

# Run tests
pytest -v

# Build Linux AppImage -> dist/PhatDoinks-x86_64.AppImage
bash packaging/build-appimage.sh

# Build single-file binary (Linux or Windows)
PHAT_DOINKS_MODE=onefile pyinstaller --noconfirm --clean packaging/phat-doinks.spec
```

</details>

---

## Contributors

- **[shameless-vibecoder](https://github.com/shameless-vibecoder)** — creator & maintainer
- **Gemini (Google Antigravity)** — v1.1–v1.2 overhaul, GUI/local model discovery, packaging, and test suite

## License

[MIT](LICENSE)
