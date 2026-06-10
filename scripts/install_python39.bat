@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

echo 正在检查 Python 3.9...

call :check_python
if %errorlevel%==0 exit /b 0

where winget >nul 2>&1
if %errorlevel% neq 0 (
    echo   错误: 未找到 winget，请手动安装 Python 3.9:
    echo   https://www.python.org/downloads/release/python-3913/
    exit /b 1
)

echo   未检测到 Python 3.9，正在通过 winget 安装...
:: 显式指定 winget 源，避免 msstore 源证书错误导致安装失败
winget install --id Python.Python.3.9 -e ^
    --source winget ^
    --accept-source-agreements ^
    --accept-package-agreements ^
    --disable-interactivity
if %errorlevel% neq 0 (
    echo   winget 安装失败，请手动安装 Python 3.9:
    echo   https://www.python.org/downloads/release/python-3913/
    exit /b 1
)

echo   安装完成，正在验证...

:: 刷新当前会话 PATH（winget 安装后 py/python 可能尚未进入 PATH）
call :refresh_path

call :check_python
if %errorlevel%==0 exit /b 0

echo   安装后仍未检测到 Python 3.9，请关闭终端后重新打开再试
exit /b 1

:check_python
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

:: winget 默认安装路径（当前会话 PATH 未更新时仍可找到）
for %%P in (
    "%LOCALAPPDATA%\Programs\Python\Python39\python.exe"
    "%ProgramFiles%\Python39\python.exe"
    "%ProgramFiles(x86)%\Python39-32\python.exe"
) do (
    if exist %%P (
        "%%~P" -c "import sys; assert sys.version_info[:2]==(3,9)" >nul 2>&1
        if !errorlevel!==0 (
            echo   已安装: %%~P
            "%%~P" --version
            set "PATH=%PATH%;%%~dpP"
            set "PATH=%PATH%;%%~dpPScripts"
            exit /b 0
        )
    )
)

exit /b 1

:refresh_path
for /f "tokens=2*" %%A in ('reg query "HKCU\Environment" /v Path 2^>nul') do set "USER_PATH=%%B"
for /f "tokens=2*" %%A in ('reg query "HKLM\SYSTEM\CurrentControlSet\Control\Session Manager\Environment" /v Path 2^>nul') do set "SYS_PATH=%%B"
if defined USER_PATH set "PATH=%USER_PATH%;%PATH%"
if defined SYS_PATH set "PATH=%SYS_PATH%;%PATH%"
exit /b 0
