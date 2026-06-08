#!/usr/bin/env bash
set -e

case "$(uname -s 2>/dev/null)" in
    MINGW*|MSYS*|CYGWIN*) export PYTHONUTF8=1 ;;
esac

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
FRONTEND_DIR="$ROOT_DIR/frontend"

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
for cmd in python3.9 python3 python; do
    if command -v "$cmd" >/dev/null 2>&1; then
        if "$cmd" -c 'import sys; assert sys.version_info[:2]==(3,9)' >/dev/null 2>&1; then
            PYTHON_BIN="$cmd"
            break
        fi
    fi
done
if [ -z "$PYTHON_BIN" ] && command -v py >/dev/null 2>&1; then
    if py -3.9 -c 'import sys; assert sys.version_info[:2]==(3,9)' >/dev/null 2>&1; then
        PYTHON_BIN="py -3.9"
    fi
fi
if [ -z "$PYTHON_BIN" ]; then
    case "$(uname -s 2>/dev/null)" in
        MINGW*|MSYS*|CYGWIN*)
            echo "  未找到 Python 3.9，正在调用 install_python39.bat..."
            cmd.exe //c "\"$ROOT_DIR/scripts/install_python39.bat\""
            for cmd in python python3.9 python3; do
                if command -v "$cmd" >/dev/null 2>&1; then
                    if "$cmd" -c 'import sys; assert sys.version_info[:2]==(3,9)' >/dev/null 2>&1; then
                        PYTHON_BIN="$cmd"
                        break
                    fi
                fi
            done
            if [ -z "$PYTHON_BIN" ] && command -v py >/dev/null 2>&1; then
                if py -3.9 -c 'import sys; assert sys.version_info[:2]==(3,9)' >/dev/null 2>&1; then
                    PYTHON_BIN="py -3.9"
                fi
            fi
            ;;
    esac
fi
if [ -z "$PYTHON_BIN" ]; then
    echo "  错误: 未找到 Python 3.9，请运行 scripts/install_python39.bat 或 start.bat"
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

echo "[5/5] 启动后端 (http://127.0.0.1:8000)..."
kill_port 8000
cd "$BACKEND_DIR"
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000 &
BACKEND_PID=$!
echo "  后端 PID: $BACKEND_PID"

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
echo "  后端 API:  http://127.0.0.1:8000"
echo "  API 文档:  http://127.0.0.1:8000/docs"
echo "  前端本机:  http://127.0.0.1:5173"
if command -v python >/dev/null 2>&1; then
    IPS=$(python "$ROOT_DIR/scripts/print_local_ips.py" 2>/dev/null || true)
    if [ -n "$IPS" ]; then
        echo "  本机局域网 IP:"
        echo "$IPS" | while read -r ip; do
            [ -n "$ip" ] && echo "    $ip  ->  http://${ip}:5173"
        done
    fi
fi
echo "  Ctrl+C 停止所有服务"
echo "============================================"

wait
