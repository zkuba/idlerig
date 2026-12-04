#!/usr/bin/env bash
# Builds dist/IdleRig-<version>-linux-x64 (single file) with Nuitka, plus dist/SHA256SUMS.
#
# Needs: python3 (3.10+), a C compiler (gcc), patchelf, and `pip install nuitka`.
#   sudo apt-get install -y build-essential patchelf
#   python3 -m pip install nuitka -r requirements.txt
#
# Build on the oldest Linux you want to support: the binary needs at least the glibc it was
# built against (CI uses Ubuntu 22.04, glibc 2.35).
set -euo pipefail
cd "$(dirname "$0")"

OUT="${1:-dist}"
PYTHON="${PYTHON:-python3}"
VERSION="$("$PYTHON" -c 'import idlerig; print(idlerig.__version__)')"
NAME="IdleRig-${VERSION}-linux-x64"   # update.py looks for exactly this asset name

echo "Running tests..."
"$PYTHON" -m pytest -q

echo "Building ${NAME} with Nuitka..."
"$PYTHON" -m nuitka \
    --onefile \
    --assume-yes-for-downloads \
    "--onefile-tempdir-spec={CACHE_DIR}/IdleRig/${VERSION}" \
    --include-package=idlerig \
    --include-data-dir=idlerig/web=idlerig/web \
    --enable-plugin=no-qt \
    --output-dir="${OUT}" \
    --output-filename="${NAME}" \
    run.py

test -f "${OUT}/${NAME}" || { echo "Build finished but ${OUT}/${NAME} was not found" >&2; exit 1; }
chmod +x "${OUT}/${NAME}"
( cd "${OUT}" && sha256sum --binary "${NAME}" > SHA256SUMS )
echo "Done: ${OUT}/${NAME}"
cat "${OUT}/SHA256SUMS"
