@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

set ROOT_DIR=%~dp0
set BACKEND_DIR=%ROOT_DIR%backend
set FRONTEND_DIR=%ROOT_DIR%frontend

title AgentWebApp

:: ===== 后端 =====
echo [1/4] 检查 Python 虚拟环境...
if not exist "%BACKEND_DIR%\.venv" (
    python -m venv "%BACKEND_DIR%\.venv"
    echo   虚拟环境已创建
)

echo [2/4] 安装 Python 依赖...
call "%BACKEND_DIR%\.venv\Scripts\activate.bat"
pip install -q -r "%BACKEND_DIR%\requirements.txt"
echo   依赖安装完成

if not exist "%BACKEND_DIR%\.env" (
    if exist "%BACKEND_DIR%\.env.example" (
        copy "%BACKEND_DIR%\.env.example" "%BACKEND_DIR%\.env" >nul
        echo   已从 .env.example 创建 .env
    )
)

echo [3/4] 启动后端 ^(http://127.0.0.1:8000^)...
start "AgentWebApp-Backend" cmd /c "cd /d %BACKEND_DIR% && call .venv\Scripts\activate.bat && python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000"

:: ===== 前端 =====
echo [4/4] 启动前端 ^(http://127.0.0.1:5173^)...
cd /d "%FRONTEND_DIR%"

if not exist "%FRONTEND_DIR%\node_modules" (
    echo   正在安装前端依赖...
    call npm install --silent
)

call npm run dev

echo.
echo ============================================
echo   后端 API:  http://127.0.0.1:8000
echo   API 文档:  http://127.0.0.1:8000/docs
echo   前端页面:  http://127.0.0.1:5173
echo   关闭此窗口即停止所有服务
echo ============================================