#!/usr/bin/env bash
# macOS / Linux：下载官方 Node.js 二进制到项目 .tools/（Vite 8 需 Node 20.19+ 或 22.12+）
set -e

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
NVMRC="$ROOT_DIR/frontend/.nvmrc"
NODE_VERSION="${NODE_VERSION:-}"

if [ -z "$NODE_VERSION" ] && [ -f "$NVMRC" ]; then
    NODE_VERSION="$(tr -d 'v \t\r\n' < "$NVMRC")"
fi
NODE_VERSION="${NODE_VERSION:-22.14.0}"

detect_node_platform() {
    local os arch
    os="$(uname -s | tr '[:upper:]' '[:lower:]')"
    arch="$(uname -m)"
    case "$arch" in
        x86_64|amd64) arch="x64" ;;
        aarch64|arm64) arch="arm64" ;;
        *)
            echo "[install_node] 不支持的 CPU 架构: $(uname -m)" >&2
            return 1
            ;;
    esac
    case "$os" in
        linux) echo "linux-${arch}" ;;
        darwin) echo "darwin-${arch}" ;;
        *)
            echo "[install_node] 当前系统 $(uname -s) 请手动安装 Node.js ${NODE_VERSION}:" >&2
            echo "  https://nodejs.org/dist/v${NODE_VERSION}/" >&2
            return 1
            ;;
    esac
}

download_file() {
    local url=$1 dest=$2
    if command -v curl >/dev/null 2>&1; then
        curl -fsSL "$url" -o "$dest"
    elif command -v wget >/dev/null 2>&1; then
        wget -q -O "$dest" "$url"
    else
        echo "[install_node] 需要 curl 或 wget 以下载 Node.js" >&2
        return 1
    fi
}

PLATFORM="$(detect_node_platform)"
INSTALL_DIR="$ROOT_DIR/.tools/node-v${NODE_VERSION}-${PLATFORM}"

if [ -x "$INSTALL_DIR/bin/node" ]; then
    echo "[install_node] 已存在: $INSTALL_DIR/bin/node ($("$INSTALL_DIR/bin/node" -v))"
    exit 0
fi

mkdir -p "$ROOT_DIR/.tools"
TARBALL="node-v${NODE_VERSION}-${PLATFORM}.tar.xz"
URL="https://nodejs.org/dist/v${NODE_VERSION}/${TARBALL}"
CACHE="$ROOT_DIR/.tools/$TARBALL"

echo "[install_node] 安装 Node.js v${NODE_VERSION} (${PLATFORM})..."
echo "[install_node] 下载 $URL"
download_file "$URL" "$CACHE"
tar -xJf "$CACHE" -C "$ROOT_DIR/.tools"
rm -f "$CACHE"

if [ ! -x "$INSTALL_DIR/bin/node" ]; then
    echo "[install_node] 解压后未找到 $INSTALL_DIR/bin/node" >&2
    exit 1
fi

echo "[install_node] 安装成功: $INSTALL_DIR/bin/node ($("$INSTALL_DIR/bin/node" -v))"
echo "[install_node] npm $("$INSTALL_DIR/bin/npm" -v)"
