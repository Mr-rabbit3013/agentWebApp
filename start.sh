#!/usr/bin/env bash
set -e

case "$(uname -s 2>/dev/null)" in
    MINGW*|MSYS*|CYGWIN*) export PYTHONUTF8=1 ;;
esac

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
FRONTEND_DIR="$ROOT_DIR/frontend"
OS_NAME="$(uname -s 2>/dev/null)"

venv_activate() {
    if [ -f "$BACKEND_DIR/.venv/Scripts/activate" ]; then
        # shellcheck source=/dev/null
        source "$BACKEND_DIR/.venv/Scripts/activate"
    else
        # shellcheck source=/dev/null
        source "$BACKEND_DIR/.venv/bin/activate"
    fi
}

run_python39() {
    if [ "$PYTHON_BIN" = "py -3.9" ]; then
        py -3.9 "$@"
    else
        "$PYTHON_BIN" "$@"
    fi
}

# 查找 Python 3.9（含 macOS Homebrew / Framework / pyenv 常见路径）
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
    local cmd
    for cmd in "${candidates[@]}"; do
        if command -v "$cmd" >/dev/null 2>&1 || [ -x "$cmd" ]; then
            if "$cmd" -c 'import sys; assert sys.version_info[:2]==(3,9)' >/dev/null 2>&1; then
                echo "$cmd"
                return 0
            fi
        fi
    done
    if command -v py >/dev/null 2>&1; then
        if py -3.9 -c 'import sys; assert sys.version_info[:2]==(3,9)' >/dev/null 2>&1; then
            echo "py -3.9"
            return 0
        fi
    fi
    return 1
}

try_install_python39() {
    case "$OS_NAME" in
        MINGW*|MSYS*|CYGWIN*)
            echo "  未找到 Python 3.9，正在调用 install_python39.bat..."
            cmd.exe //c "\"$ROOT_DIR/scripts/install_python39.bat\""
            ;;
        Darwin|Linux)
            if [ -x "$ROOT_DIR/scripts/install_python39.sh" ]; then
                echo "  未找到 Python 3.9，正在调用 scripts/install_python39.sh..."
                bash "$ROOT_DIR/scripts/install_python39.sh"
            fi
            ;;
    esac
}

cleanup() {
    echo ""
    echo "正在停止所有服务..."
    kill $BACKEND_PID 2>/dev/null
    kill $FRONTEND_PID 2>/dev/null
    wait $BACKEND_PID 2>/dev/null
    wait $FRONTEND_PID 2>/dev/null
    echo "已停止所有服务"
}
trap cleanup EXIT INT TERM

# 清理占用端口的旧进程，避免多个 uvicorn 同时运行
kill_port() {
    local port=$1
    local pids
    pids=$(lsof -ti :"$port" 2>/dev/null || true)
    if [ -n "$pids" ]; then
        echo "  清理端口 $port 上的旧进程: $pids"
        kill $pids 2>/dev/null || true
        sleep 1
    fi
}

# 等待后端 /api/v1/health 可访问后再启动前端，避免 Vite 代理 ETIMEDOUT
wait_for_backend() {
    local url="http://127.0.0.1:8000/api/v1/health"
    local max_wait="${BACKEND_WAIT_SECONDS:-90}"
    local i=0
    echo "  等待后端就绪 (最多 ${max_wait}s)..."
    while [ "$i" -lt "$max_wait" ]; do
        if curl -sf --max-time 2 "$url" >/dev/null 2>&1; then
            echo "  后端已就绪: $url"
            return 0
        fi
        sleep 1
        i=$((i + 1))
    done
    echo "  警告: 后端 ${max_wait}s 内未响应，前端代理可能暂时失败"
    return 1
}

# ===== 后端 =====
echo "[1/5] 检查 Python 3.9..."
PYTHON_BIN="$(find_python39 || true)"
if [ -z "$PYTHON_BIN" ]; then
    try_install_python39
    PYTHON_BIN="$(find_python39 || true)"
fi
if [ -z "$PYTHON_BIN" ]; then
    echo "  错误: 未找到 Python 3.9（engine_core 依赖要求 Python 3.9）"
    case "$OS_NAME" in
        Darwin)
            echo "  macOS 请执行: brew install python@3.9"
            echo "  或运行: ./scripts/install_python39.sh"
            ;;
        MINGW*|MSYS*|CYGWIN*)
            echo "  Windows 请运行: scripts/install_python39.bat 或 start.bat"
            ;;
        *)
            echo "  请运行: ./scripts/install_python39.sh"
            ;;
    esac
    exit 1
fi
if [ "$PYTHON_BIN" = "py -3.9" ]; then
    echo "  使用: py -3.9 ($(py -3.9 --version))"
else
    echo "  使用: $PYTHON_BIN ($("$PYTHON_BIN" --version))"
fi

echo "[2/5] 检查 Python 虚拟环境..."
if [ ! -d "$BACKEND_DIR/.venv" ]; then
    run_python39 -m venv "$BACKEND_DIR/.venv"
    echo "  虚拟环境已创建 (Python 3.9)"
fi

echo "[3/5] 安装 Python 依赖..."
venv_activate
if ! python -c 'import sys; assert sys.version_info[:2]==(3,9)' >/dev/null 2>&1; then
    echo "  虚拟环境非 Python 3.9，正在重建..."
    deactivate 2>/dev/null || true
    rm -rf "$BACKEND_DIR/.venv"
    run_python39 -m venv "$BACKEND_DIR/.venv"
    venv_activate
fi
pip install -r "$BACKEND_DIR/requirements.txt"
echo "  requirements 安装完成"

echo "[4/5] 检查 backend/libs 本地 wheel..."
cd "$BACKEND_DIR"
python -m app.core.bootstrap_libs

if [ ! -f "$BACKEND_DIR/.env" ] && [ -f "$BACKEND_DIR/.env.example" ]; then
    cp "$BACKEND_DIR/.env.example" "$BACKEND_DIR/.env"
    echo "  已从 .env.example 创建 .env"
fi

echo "[5/5] 启动后端 (0.0.0.0:8000)..."
kill_port 8000
cd "$BACKEND_DIR"
python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000 &
BACKEND_PID=$!
echo "  后端 PID: $BACKEND_PID"
wait_for_backend || true

# ===== 前端 =====
echo "      启动前端 (0.0.0.0:5173)..."
kill_port 5173
cd "$FRONTEND_DIR"

if [ ! -d "$FRONTEND_DIR/node_modules" ]; then
    echo "  正在安装前端依赖..."
    npm install --silent
fi

npm run dev &
FRONTEND_PID=$!
echo "  前端 PID: $FRONTEND_PID"

echo ""
echo "============================================"
echo "  后端本机:  http://127.0.0.1:8000"
echo "  API 文档:  http://127.0.0.1:8000/docs"
echo "  前端本机:  http://127.0.0.1:5173"
if command -v python >/dev/null 2>&1; then
    IPS=$(python "$ROOT_DIR/scripts/print_local_ips.py" 2>/dev/null || true)
elif command -v python3 >/dev/null 2>&1; then
    IPS=$(python3 "$ROOT_DIR/scripts/print_local_ips.py" 2>/dev/null || true)
fi
if [ -n "${IPS:-}" ]; then
    echo "  本机局域网 IP:"
    echo "$IPS" | while read -r ip; do
        [ -n "$ip" ] && echo "    $ip  ->  后端 http://${ip}:8000  前端 http://${ip}:5173"
    done
fi
echo "  Ctrl+C 停止所有服务"
echo "============================================"

wait
