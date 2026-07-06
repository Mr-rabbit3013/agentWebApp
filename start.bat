@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
set PYTHONUTF8=1

set ROOT_DIR=%~dp0
set BACKEND_DIR=%ROOT_DIR%backend
set FRONTEND_DIR=%ROOT_DIR%frontend

title AgentWebApp

:: ===== 后端 =====
echo [1/6] 检查 Python 3.9...
set PYTHON_CMD=
set PYTHON_ARGS=

call :find_python39
if defined PYTHON_CMD goto :python_ready

echo   未找到 Python 3.9，正在自动安装...
call "%ROOT_DIR%scripts\install_python39.bat"
if errorlevel 1 exit /b 1

call :refresh_path
call :find_python39
if defined PYTHON_CMD goto :python_ready

echo   错误: 安装后仍未找到 Python 3.9，请关闭终端后重试
exit /b 1

:find_python39
set PYTHON_CMD=
set PYTHON_ARGS=

py -3.9 -c "import sys; assert sys.version_info[:2]==(3,9)" >nul 2>&1
if !errorlevel!==0 (
    set PYTHON_CMD=py
    set PYTHON_ARGS=-3.9
    exit /b 0
)

python -c "import sys; assert sys.version_info[:2]==(3,9)" >nul 2>&1
if !errorlevel!==0 (
    set PYTHON_CMD=python
    set PYTHON_ARGS=
    exit /b 0
)

for %%P in (
    "%LOCALAPPDATA%\Programs\Python\Python39\python.exe"
    "%ProgramFiles%\Python39\python.exe"
    "%ProgramFiles(x86)%\Python39-32\python.exe"
) do (
    if exist %%P (
        "%%~P" -c "import sys; assert sys.version_info[:2]==(3,9)" >nul 2>&1
        if !errorlevel!==0 (
            set "PYTHON_CMD=%%~P"
            set PYTHON_ARGS=
            set "PATH=!PATH!;%%~dpP;%%~dpPScripts"
            exit /b 0
        )
    )
)
exit /b 1

:refresh_path
for /f "tokens=2*" %%A in ('reg query "HKCU\Environment" /v Path 2^>nul') do set "USER_PATH=%%B"
for /f "tokens=2*" %%A in ('reg query "HKLM\SYSTEM\CurrentControlSet\Control\Session Manager\Environment" /v Path 2^>nul') do set "SYS_PATH=%%B"
if defined USER_PATH set "PATH=!USER_PATH!;!PATH!"
if defined SYS_PATH set "PATH=!SYS_PATH!;!PATH!"
exit /b 0

:add_node_paths
if exist "%ProgramFiles%\nodejs\" (
    set "PATH=%ProgramFiles%\nodejs;!PATH!"
)
if exist "%APPDATA%\npm\" (
    set "PATH=%APPDATA%\npm;!PATH!"
)
exit /b 0

:find_node
set NODE_OK=0
where npm >nul 2>&1
if !errorlevel!==0 set NODE_OK=1
if !NODE_OK!==0 if exist "%ProgramFiles%\nodejs\npm.cmd" (
    set "PATH=%ProgramFiles%\nodejs;!PATH!"
    where npm >nul 2>&1
    if !errorlevel!==0 set NODE_OK=1
)
exit /b 0

:python_ready
echo   使用: !PYTHON_CMD! !PYTHON_ARGS!

echo [2/6] 检查 Python 虚拟环境...
if not exist "%BACKEND_DIR%\.venv" (
    !PYTHON_CMD! !PYTHON_ARGS! -m venv "%BACKEND_DIR%\.venv"
    echo   虚拟环境已创建 ^(Python 3.9^)
)

echo [3/6] 安装 Python 依赖...
call "%BACKEND_DIR%\.venv\Scripts\activate.bat"
python -c "import sys; assert sys.version_info[:2]==(3,9)" >nul 2>&1
if !errorlevel! neq 0 (
    echo   虚拟环境非 Python 3.9，正在重建...
    call deactivate 2>nul
    rmdir /s /q "%BACKEND_DIR%\.venv"
    !PYTHON_CMD! !PYTHON_ARGS! -m venv "%BACKEND_DIR%\.venv"
    call "%BACKEND_DIR%\.venv\Scripts\activate.bat"
)
pip install -q -r "%BACKEND_DIR%\requirements.txt"
if errorlevel 1 (
    echo   错误: pip 安装失败
    exit /b 1
)
echo   requirements 安装完成

echo [4/6] 检查 backend/libs 本地 wheel...
cd /d "%BACKEND_DIR%"
python -m app.core.bootstrap_libs
if errorlevel 1 (
    echo   错误: engine 依赖 bootstrap 失败
    exit /b 1
)

if not exist "%BACKEND_DIR%\.env" (
    if exist "%BACKEND_DIR%\.env.example" (
        copy "%BACKEND_DIR%\.env.example" "%BACKEND_DIR%\.env" >nul
        echo   已从 .env.example 创建 .env
    )
)

echo [5/6] 启动后端 ^(http://127.0.0.1:8000^)...
echo   提示: 8000 为 API 服务；浏览器请访问 http://127.0.0.1:5173 打开前端
start "AgentWebApp-Backend" cmd /k "cd /d %BACKEND_DIR% && call .venv\Scripts\activate.bat && python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000"

:: ===== 前端 =====
echo [6/6] 检查 Node.js / npm...
call :add_node_paths
call :find_node
where npm >nul 2>&1
if errorlevel 1 (
    echo   未找到 npm，正在自动安装 Node.js LTS...
    call "%ROOT_DIR%scripts\install_node.bat"
    if errorlevel 1 exit /b 1
    call :refresh_path
    call :add_node_paths
    call :find_node
    where npm >nul 2>&1
    if errorlevel 1 (
        echo   错误: 仍未找到 npm，请关闭终端后重试，或手动安装 https://nodejs.org/
        exit /b 1
    )
)
node -e "const [a,b]=process.versions.node.split('.').map(Number);const ok=(a===20&&b>=19)||a===21||(a===22&&b>=12)||a>22;process.exit(ok?0:1)" >nul 2>&1
if errorlevel 1 (
    echo   错误: Node 版本过低 ^(当前:
    for /f "delims=" %%V in ('node -v 2^>nul') do echo     %%V^)
    echo   Vite 8 需要 Node 20.19+ 或 22.12+，请安装 https://nodejs.org/
    exit /b 1
)
for /f "delims=" %%V in ('node -v 2^>nul') do echo   使用: node %%V
for /f "delims=" %%V in ('npm -v 2^>nul') do echo   使用: npm  %%V

echo       启动前端 ^(http://127.0.0.1:5173^)...
cd /d "%FRONTEND_DIR%"

if not exist "%FRONTEND_DIR%\node_modules" (
    echo   正在安装前端依赖 ^(npm install^)...
    call npm install
    if errorlevel 1 (
        echo   错误: npm install 失败
        exit /b 1
    )
)

echo.
echo   本机局域网 IP ^(供他人访问前端^):
python "%ROOT_DIR%scripts\print_local_ips.py" 2>nul
echo.

echo   正在启动 Vite 开发服务器...
echo   启动成功后请在浏览器打开: http://127.0.0.1:5173
echo.

call npm run dev
if errorlevel 1 (
    echo.
    echo   错误: 前端启动失败，请检查上方 npm 报错
    exit /b 1
)

echo.
echo ============================================
echo   后端 API:  http://127.0.0.1:8000
echo   API 文档:  http://127.0.0.1:8000/docs
echo   前端本机:  http://127.0.0.1:5173
echo   关闭此窗口即停止前端；后端在独立窗口中运行
echo ============================================
