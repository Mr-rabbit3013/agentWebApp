#!/usr/bin/env bash
# macOS / Linux：安装或定位 Python 3.9（engine_core wheel 要求）
set -e

echo "[install_python39] 查找本机 Python 3.9..."

find_python39() {
    local candidates=(
        python3.9
        /opt/homebrew/bin/python3.9
        /opt/homebrew/opt/python@3.9/bin/python3.9
        /usr/local/bin/python3.9
        /usr/local/opt/python@3.9/bin/python3.9
        /Library/Frameworks/Python.framework/Versions/3.9/bin/python3.9
    )
    if command -v pyenv >/dev/null 2>&1; then
        local pyenv_bin
        pyenv_bin="$(pyenv which python3.9 2>/dev/null || true)"
        if [ -n "$pyenv_bin" ] && [ -x "$pyenv_bin" ]; then
            candidates=("$pyenv_bin" "${candidates[@]}")
        fi
    fi
    local c
    for c in "${candidates[@]}"; do
        if command -v "$c" >/dev/null 2>&1 || [ -x "$c" ]; then
            if "$c" -c 'import sys; assert sys.version_info[:2]==(3,9)' >/dev/null 2>&1; then
                echo "$c"
                return 0
            fi
        fi
    done
    return 1
}

FOUND="$(find_python39 || true)"
if [ -n "$FOUND" ]; then
    echo "[install_python39] 已存在: $FOUND ($("$FOUND" --version))"
    exit 0
fi

OS="$(uname -s)"
case "$OS" in
    Darwin)
        if command -v brew >/dev/null 2>&1; then
            echo "[install_python39] 通过 Homebrew 安装 python@3.9..."
            brew install python@3.9
            FOUND="$(find_python39 || true)"
            if [ -n "$FOUND" ]; then
                echo "[install_python39] 安装成功: $FOUND ($("$FOUND" --version))"
                exit 0
            fi
        fi
        echo "[install_python39] 未找到 Python 3.9。可选方案："
        echo "  1) brew install python@3.9"
        echo "  2) 从 https://www.python.org/downloads/release/python-3913/ 安装 3.9 安装包"
        echo "  3) pyenv install 3.9.18 && pyenv local 3.9.18"
        exit 1
        ;;
    Linux)
        echo "[install_python39] Linux 请手动安装 Python 3.9，例如："
        echo "  sudo apt install python3.9 python3.9-venv   # Debian/Ubuntu"
        echo "  sudo dnf install python3.9                    # Fedora"
        exit 1
        ;;
    *)
        echo "[install_python39] 当前系统 $OS 请手动安装 Python 3.9"
        exit 1
        ;;
esac
