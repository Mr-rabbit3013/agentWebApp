#!/usr/bin/env bash
set -e

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
FRONTEND_DIR="$ROOT_DIR/frontend"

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

# ===== 后端 =====
echo "[1/5] 检查 Python 3.9..."
PYTHON_BIN=""
for cmd in python3.9 python3; do
    if command -v "$cmd" >/dev/null 2>&1; then
        ver=$("$cmd" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")' 2>/dev/null || echo "")
        if [ "$ver" = "3.9" ]; then
            PYTHON_BIN="$cmd"
            break
        fi
    fi
done
if [ -z "$PYTHON_BIN" ]; then
    echo "  错误: 未找到 Python 3.9，请先安装 python3.9"
    exit 1
fi
echo "  使用: $PYTHON_BIN ($($PYTHON_BIN --version))"

echo "[2/5] 检查 Python 虚拟环境..."
if [ ! -d "$BACKEND_DIR/.venv" ]; then
    "$PYTHON_BIN" -m venv "$BACKEND_DIR/.venv"
    echo "  虚拟环境已创建 (Python 3.9)"
fi

echo "[3/5] 安装 Python 依赖..."
source "$BACKEND_DIR/.venv/bin/activate"
VENV_PY=$(python -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
if [ "$VENV_PY" != "3.9" ]; then
    echo "  虚拟环境非 Python 3.9，正在重建..."
    deactivate 2>/dev/null || true
    rm -rf "$BACKEND_DIR/.venv"
    "$PYTHON_BIN" -m venv "$BACKEND_DIR/.venv"
    source "$BACKEND_DIR/.venv/bin/activate"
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

echo "[5/5] 启动后端 (http://127.0.0.1:8000)..."
kill_port 8000
cd "$BACKEND_DIR"
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000 &
BACKEND_PID=$!
echo "  后端 PID: $BACKEND_PID"

# ===== 前端 =====
echo "      启动前端 (http://127.0.0.1:5173)..."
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
echo "  后端 API:  http://127.0.0.1:8000"
echo "  API 文档:  http://127.0.0.1:8000/docs"
echo "  前端页面:  http://127.0.0.1:5173"
echo "  Ctrl+C 停止所有服务"
echo "============================================"

wait
