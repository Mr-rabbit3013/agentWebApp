@echo off
chcp 65001 >nul
setlocal

echo 正在检查 Python 3.9...

py -3.9 -c "import sys; assert sys.version_info[:2]==(3,9)" >nul 2>&1
if %errorlevel%==0 (
    echo   已安装: py -3.9
    py -3.9 --version
    exit /b 0
)

python -c "import sys; assert sys.version_info[:2]==(3,9)" >nul 2>&1
if %errorlevel%==0 (
    echo   已安装: python
    python --version
    exit /b 0
)

where winget >nul 2>&1
if %errorlevel% neq 0 (
    echo   错误: 未找到 winget，请手动安装 Python 3.9:
    echo   https://www.python.org/downloads/release/python-3913/
    exit /b 1
)

echo   未检测到 Python 3.9，正在通过 winget 安装...
winget install --id Python.Python.3.9 -e ^
    --accept-source-agreements ^
    --accept-package-agreements ^
    --disable-interactivity
if %errorlevel% neq 0 (
    echo   winget 安装失败，请手动安装 Python 3.9
    exit /b 1
)

echo   安装完成，正在验证...
py -3.9 -c "import sys; assert sys.version_info[:2]==(3,9)" >nul 2>&1
if %errorlevel%==0 (
    py -3.9 --version
    exit /b 0
)

python -c "import sys; assert sys.version_info[:2]==(3,9)" >nul 2>&1
if %errorlevel%==0 (
    python --version
    exit /b 0
)

echo   安装后仍未检测到 Python 3.9，请关闭终端后重新打开再试
exit /b 1
