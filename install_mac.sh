#!/bin/bash
# Stem Splitter for Apple Silicon Macs: installer and updater.
#
# Install (paste into Terminal):
#   curl -fsSL https://raw.githubusercontent.com/msaligumba-hub/stemsplitter/main/install_mac.sh | bash
#
# It puts the app in ~/Library/Application Support/StemSplitter/app and a
# "Stem Splitter" app in your Applications folder (~/Applications).
set -eo pipefail

REPO="msaligumba-hub/stemsplitter"
APP_HOME="$HOME/Library/Application Support/StemSplitter/app"
APP_BUNDLE="$HOME/Applications/Stem Splitter.app"
MODE="${1:-}"

say() { printf '\n==> %s\n' "$*"; }
fail() { printf '\n[!] %s\n' "$*"; exit 1; }

[ "$(uname -s)" = "Darwin" ] || fail "This installer is for macOS."
if [ "$(uname -m)" != "arm64" ]; then
  fail "Stem Splitter needs a Mac with Apple Silicon (M1 or newer). Intel Macs are not supported."
fi

mkdir -p "$APP_HOME"

if [ "$MODE" != "--update" ]; then
  say "Downloading Stem Splitter..."
  if [ -n "${STEMSPLITTER_SOURCE:-}" ]; then
    SRC="$STEMSPLITTER_SOURCE"          # used by the automatic tests
  else
    TMP="$(mktemp -d)"
    curl -fsSL "https://codeload.github.com/$REPO/zip/refs/heads/main" -o "$TMP/app.zip"
    unzip -q "$TMP/app.zip" -d "$TMP"
    SRC="$(find "$TMP" -maxdepth 1 -mindepth 1 -type d | head -1)"
  fi
  find "$SRC" -maxdepth 1 -type f \( -name '*.py' -o -name '*.txt' -o -name '*.json' \
       -o -name '*.sh' -o -name '*.icns' -o -name '*.md' \) -exec cp {} "$APP_HOME/" \;
fi

# uv: a small tool that installs Python and libraries quickly (no admin needed)
export PATH="$HOME/.local/bin:$PATH"
if ! command -v uv >/dev/null 2>&1; then
  say "Installing uv (Python installer)..."
  curl -LsSf https://astral.sh/uv/install.sh | env UV_NO_MODIFY_PATH=1 sh
  export PATH="$HOME/.local/bin:$PATH"
fi

cd "$APP_HOME"
if [ ! -x ".venv/bin/python" ]; then
  say "Setting up Python 3.11..."
  uv venv --python 3.11 .venv
fi
PY="$APP_HOME/.venv/bin/python"

say "Installing the AI engine and libraries (about 1.5 GB, a few minutes)..."
uv pip install --python "$PY" -r requirements-mac.txt
uv pip install --python "$PY" --no-deps "audio-separator==0.49.1"
uv pip install --python "$PY" --no-deps "basic-pitch==0.4.0"   # notes for tabs (ONNX model, no TensorFlow)

"$PY" -c "import tkinter; tkinter.Tcl()" || fail "Python's window toolkit (Tk) is missing."
"$PY" -c "import torch; print('    Apple GPU (Metal):', 'yes' if torch.backends.mps.is_available() else 'not available, the CPU will be used')"

say "Creating the Stem Splitter app..."
mkdir -p "$APP_BUNDLE/Contents/MacOS" "$APP_BUNDLE/Contents/Resources"
cat > "$APP_BUNDLE/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Stem Splitter</string>
  <key>CFBundleDisplayName</key><string>Stem Splitter</string>
  <key>CFBundleIdentifier</key><string>io.github.msaligumba-hub.stemsplitter</string>
  <key>CFBundleExecutable</key><string>StemSplitter</string>
  <key>CFBundleIconFile</key><string>icon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
PLIST
cat > "$APP_BUNDLE/Contents/MacOS/StemSplitter" <<'LAUNCH'
#!/bin/bash
APP_HOME="$HOME/Library/Application Support/StemSplitter/app"
cd "$APP_HOME" || exit 1
exec "$APP_HOME/.venv/bin/python" app.py >> "$HOME/Library/Application Support/StemSplitter/console_log.txt" 2>&1
LAUNCH
chmod +x "$APP_BUNDLE/Contents/MacOS/StemSplitter"
[ -f "$APP_HOME/icon.icns" ] && cp "$APP_HOME/icon.icns" "$APP_BUNDLE/Contents/Resources/icon.icns"
touch "$APP_BUNDLE"

if [ "$MODE" = "--update" ]; then
  open "$APP_BUNDLE"
  exit 0
fi

say "Done! Stem Splitter is in your Applications folder (in your home folder)."
echo "    Tip: drag it to the Dock to keep it handy."
if [ -z "${CI:-}" ]; then
  open "$APP_BUNDLE"
fi
