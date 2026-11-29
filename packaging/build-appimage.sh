#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ARCH="${ARCH:-$(uname -m)}"
PYTHON_BIN="${PYTHON_BIN:-python3}"
PYINSTALLER_BIN="${PYINSTALLER_BIN:-pyinstaller}"
OUTPUT_APPIMAGE="${OUTPUT_APPIMAGE:-$ROOT_DIR/dist/PhatDoinks-${ARCH}.AppImage}"

echo "==> Building PyInstaller bundle (onedir)..."
cd "$ROOT_DIR"
rm -rf "$ROOT_DIR/build" "$ROOT_DIR/AppDir" "$ROOT_DIR/dist/phat-doinks"
PHAT_DOINKS_MODE=onedir "$PYINSTALLER_BIN" --noconfirm --clean packaging/phat-doinks.spec

echo "==> Assembling AppDir..."
mkdir -p "$ROOT_DIR/AppDir/usr/bin"
cp -a "$ROOT_DIR/dist/phat-doinks" "$ROOT_DIR/AppDir/usr/bin/phat-doinks"
cp "$ROOT_DIR/packaging/phat-doinks.desktop" "$ROOT_DIR/AppDir/phat-doinks.desktop"
cp "$ROOT_DIR/src/meme_sorter/assets/icon.png" "$ROOT_DIR/AppDir/phat-doinks.png"
cp "$ROOT_DIR/src/meme_sorter/assets/icon.png" "$ROOT_DIR/AppDir/.DirIcon"

cat > "$ROOT_DIR/AppDir/AppRun" <<'EOF'
#!/usr/bin/env bash
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/bin/phat-doinks/phat-doinks" "$@"
EOF
chmod +x "$ROOT_DIR/AppDir/AppRun"

APPIMAGETOOL="${APPIMAGETOOL:-}"
if [[ -z "$APPIMAGETOOL" ]]; then
    if command -v appimagetool >/dev/null 2>&1; then
        APPIMAGETOOL="$(command -v appimagetool)"
    else
        APPIMAGETOOL="/tmp/appimagetool-${ARCH}.AppImage"
        if [[ ! -x "$APPIMAGETOOL" ]]; then
            echo "==> Downloading appimagetool (${ARCH})..."
            curl -fsSL \
                "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-${ARCH}.AppImage" \
                -o "$APPIMAGETOOL"
            chmod +x "$APPIMAGETOOL"
        fi
    fi
fi

echo "==> Packing AppImage -> $OUTPUT_APPIMAGE"
mkdir -p "$(dirname "$OUTPUT_APPIMAGE")"
ARCH="$ARCH" APPIMAGE_EXTRACT_AND_RUN=1 "$APPIMAGETOOL" "$ROOT_DIR/AppDir" "$OUTPUT_APPIMAGE"
chmod +x "$OUTPUT_APPIMAGE"

echo "==> Done: $OUTPUT_APPIMAGE"
ls -lh "$OUTPUT_APPIMAGE"
