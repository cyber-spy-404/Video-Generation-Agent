#!/usr/bin/env bash
# Headless Python 3.11+ bootstrap for VoiceStudio under CyberShorts Web App (Linux / Pterodactyl / VPS, no Electron)
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VS_ROOT="${VOICESTUDIO_ROOT:-${APP_DIR}/storage/voicestudio}"
REPO_DIR="${VOICESTUDIO_RESOURCES_DIR:-${VS_ROOT}/repo}"
VENV_DIR="${VOICESTUDIO_VENV_DIR:-${VS_ROOT}/venv}"
DATA_DIR="${OMNIVOICE_DATA_DIR:-${VS_ROOT}/data}"
ENGINES_DIR="${OMNIVOICE_ENGINES_DIR:-${VS_ROOT}/engines}"
CACHE_DIR="${OMNIVOICE_CACHE_DIR:-${VS_ROOT}/models}"
LOG_DIR="${APP_DIR}/storage/logs"

mkdir -p "$VS_ROOT" "$DATA_DIR" "$ENGINES_DIR" "$CACHE_DIR" "$LOG_DIR"

echo "[VoiceStudio Setup] Root: $VS_ROOT"
echo "[VoiceStudio Setup] Repo: $REPO_DIR"
echo "[VoiceStudio Setup] Venv: $VENV_DIR"

# 1. Ensure uv is installed (userspace install, zero sudo needed for containers/Pterodactyl)
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
if ! command -v uv >/dev/null 2>&1; then
  echo "[VoiceStudio Setup] Installing uv package manager in user space..."
  if command -v curl >/dev/null 2>&1; then
    curl -LsSf https://astral.sh/uv/install.sh | sh || true
  fi
  if ! command -v uv >/dev/null 2>&1 && command -v python3 >/dev/null 2>&1; then
    python3 -m pip install --user --no-cache-dir --break-system-packages uv \
      || python3 -m pip install --user --no-cache-dir uv
    PY_USER_BIN="$(python3 -c 'import site; print(site.USER_BASE)')/bin"
    export PATH="${PY_USER_BIN}:$PATH"
  fi
  if ! command -v uv >/dev/null 2>&1; then
    echo "[VoiceStudio Setup] ERROR: Failed to install uv package manager." >&2
    exit 1
  fi
fi

# 2. Fetch VoiceStudio backend repo if backend/main.py is missing (git clone or pure Python tarball fallback)
if [ ! -f "${REPO_DIR}/backend/main.py" ]; then
  echo "[VoiceStudio Setup] Fetching https://github.com/debpalash/VoiceStudio.git ..."
  rm -rf "$REPO_DIR"
  if command -v git >/dev/null 2>&1; then
    git clone --depth 1 https://github.com/debpalash/VoiceStudio.git "$REPO_DIR"
  elif command -v python3 >/dev/null 2>&1; then
    python3 - "$REPO_DIR" << 'PYEOF'
import os, sys, tarfile, urllib.request
dest = sys.argv[1]
tgz = dest + ".tar.gz"
urllib.request.urlretrieve("https://github.com/debpalash/VoiceStudio/archive/refs/heads/main.tar.gz", tgz)
with tarfile.open(tgz, "r:gz") as tf:
    top_dirs = [m.name.split("/")[0] for m in tf.getmembers() if "/" in m.name and not m.name.startswith("pax_")]
    top = top_dirs[0]
    tf.extractall(os.path.dirname(dest))
os.rename(os.path.join(os.path.dirname(dest), top), dest)
os.remove(tgz)
PYEOF
  else
    echo "[VoiceStudio Setup] ERROR: Neither git nor python3 found to fetch VoiceStudio." >&2
    exit 1
  fi
fi

# 3. Install Python 3.11 + sync dependencies in isolated venv
export UV_PYTHON_INSTALL_DIR="${VS_ROOT}/python"
export UV_CACHE_DIR="${VS_ROOT}/uv-cache"
export UV_PROJECT_ENVIRONMENT="$VENV_DIR"
export UV_HTTP_TIMEOUT=600

echo "[VoiceStudio Setup] Installing Python 3.11..."
uv python install 3.11

echo "[VoiceStudio Setup] Creating Python 3.11 virtualenv..."
uv venv "$VENV_DIR" --python 3.11 --allow-existing

if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi >/dev/null 2>&1; then
  TORCH_GROUP="cuda"
else
  TORCH_GROUP="cpu"
fi
echo "[VoiceStudio Setup] Installing dependencies (--group ${TORCH_GROUP})..."
cd "$REPO_DIR"
if [ -f "uv.lock" ]; then
  uv sync --frozen --no-default-groups --group "$TORCH_GROUP"
else
  uv sync --no-default-groups --group "$TORCH_GROUP"
fi

"${VENV_DIR}/bin/python" -c "import torch, fastapi, uvicorn; print('VOICESTUDIO_LINUX_READY torch=' + torch.__version__)"
rm -rf "${VS_ROOT}/uv-cache"
echo "[VoiceStudio Setup] Headless Python 3.11 VoiceStudio backend is ready!"
