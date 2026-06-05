@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

set ROOT_DIR=%~dp0
set BACKEND_DIR=%ROOT_DIR%backend
set FRONTEND_DIR=%ROOT_DIR%frontend

title AgentWebApp

:: ===== 后端 =====
echo [1/5] 检查 Python 3.9...
set PYTHON_BIN=
where py >nul 2>&1
if %errorlevel%==0 (
    py -3.9 -c "import sys" >nul 2>&1
    if !errorlevel!==0 set PYTHON_BIN=py -3.9
)
if not defined PYTHON_BIN (
    python -c "import sys; assert sys.version_info[:2]==(3,9)" >nul 2>&1
    if !errorlevel!==0 set PYTHON_BIN=python
)
if not defined PYTHON_BIN (
    echo   错误: 未找到 Python 3.9
    exit /b 1
)

echo [2/5] 检查 Python 虚拟环境...
if not exist "%BACKEND_DIR%\.venv" (
    %PYTHON_BIN% -m venv "%BACKEND_DIR%\.venv"
    echo   虚拟环境已创建 ^(Python 3.9^)
)

echo [3/5] 安装 Python 依赖...
call "%BACKEND_DIR%\.venv\Scripts\activate.bat"
pip install -q -r "%BACKEND_DIR%\requirements.txt"
echo   requirements 安装完成

echo [4/5] 检查 backend/libs 本地 wheel...
cd /d "%BACKEND_DIR%"
python -m app.core.bootstrap_libs

if not exist "%BACKEND_DIR%\.env" (
    if exist "%BACKEND_DIR%\.env.example" (
        copy "%BACKEND_DIR%\.env.example" "%BACKEND_DIR%\.env" >nul
        echo   已从 .env.example 创建 .env
    )
)

echo [5/5] 启动后端 ^(http://127.0.0.1:8000^)...
start "AgentWebApp-Backend" cmd /c "cd /d %BACKEND_DIR% && call .venv\Scripts\activate.bat && python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000"

:: ===== 前端 =====
echo       启动前端 ^(http://127.0.0.1:5173^)...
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