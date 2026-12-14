#!/usr/bin/env sh
set -eu

VERSION="${WATTMETER_VERSION:-latest}"
INSTALL_DIR="${WATTMETER_INSTALL_DIR:-$HOME/.local/bin}"

OS_RAW="$(uname -s)"
case "$OS_RAW" in
    Darwin) OS="macos" ;;
    Linux) OS="linux" ;;
    *)
        echo "Unsupported OS: $OS_RAW" >&2
        exit 1
        ;;
esac

ARCH_RAW="$(uname -m)"
case "$ARCH_RAW" in
    x86_64|amd64) ARCH="x86_64" ;;
    arm64|aarch64) ARCH="arm64" ;;
    *)
        echo "Unsupported architecture: $ARCH_RAW" >&2
        exit 1
        ;;
esac

ASSET="wattmeter-${OS}-${ARCH}.tar.gz"
if [ "$VERSION" = "latest" ]; then
    URL="https://github.com/Ismail554/wattmeter/releases/latest/download/${ASSET}"
else
    URL="https://github.com/Ismail554/wattmeter/releases/download/${VERSION}/${ASSET}"
fi

TMP_DIR="$(mktemp -d)"
cleanup() {
    rm -rf "$TMP_DIR"
}
trap cleanup EXIT INT TERM

ARCHIVE_PATH="${TMP_DIR}/${ASSET}"

echo "Downloading WattMeter (${VERSION}) for ${OS}/${ARCH}..."
if command -v curl >/dev/null 2>&1; then
    curl -fsSL "$URL" -o "$ARCHIVE_PATH"
elif command -v wget >/dev/null 2>&1; then
    wget -qO "$ARCHIVE_PATH" "$URL"
else
    echo "Error: curl or wget is required to download WattMeter." >&2
    exit 1
fi

tar -xzf "$ARCHIVE_PATH" -C "$TMP_DIR"

mkdir -p "$INSTALL_DIR"
TARGET="${INSTALL_DIR}/wattmeter"
cp "${TMP_DIR}/wattmeter" "$TARGET"
chmod +x "$TARGET"

if [ "$OS" = "macos" ] && command -v xattr >/dev/null 2>&1; then
    xattr -d com.apple.quarantine "$TARGET" 2>/dev/null || true
fi

INSTALLED_VERSION="$("$TARGET" --version)"
echo ""
echo "Installed ${INSTALLED_VERSION} to ${TARGET}"

case ":${PATH}:" in
    *":${INSTALL_DIR}:"*)
        ;;
    *)
        SHELL_NAME="$(basename "${SHELL:-sh}")"
        if [ "$SHELL_NAME" = "zsh" ]; then
            RC_FILE="~/.zshrc"
        elif [ "$SHELL_NAME" = "bash" ]; then
            RC_FILE="~/.bashrc"
        else
            RC_FILE="your shell profile"
        fi
        echo ""
        echo "Note: ${INSTALL_DIR} is not on your PATH. Add it by running:"
        echo "  echo 'export PATH=\"${INSTALL_DIR}:\$PATH\"' >> ${RC_FILE}"
        echo "  export PATH=\"${INSTALL_DIR}:\$PATH\""
        ;;
esac

echo ""
echo "Next steps:"
echo "  wattmeter now"
echo "  wattmeter daemon install"
