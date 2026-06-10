@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

echo 正在检查 Node.js / npm...

call :check_node
if %errorlevel%==0 exit /b 0

where winget >nul 2>&1
if %errorlevel% neq 0 (
    echo   错误: 未找到 winget，请手动安装 Node.js LTS:
    echo   https://nodejs.org/
    exit /b 1
)

echo   未检测到 npm，正在通过 winget 安装 Node.js LTS...
winget install --id OpenJS.NodeJS.LTS -e ^
    --source winget ^
    --accept-source-agreements ^
    --accept-package-agreements ^
    --disable-interactivity
if %errorlevel% neq 0 (
    echo   winget 安装失败，请手动安装 Node.js LTS:
    echo   https://nodejs.org/
    exit /b 1
)

echo   安装完成，正在验证...
call :refresh_path
call :add_node_paths
call :check_node
if %errorlevel%==0 exit /b 0

echo   安装后仍未检测到 npm，请关闭终端后重新打开再试
exit /b 1

:check_node
where npm >nul 2>&1
if %errorlevel%==0 (
    echo   已安装: npm
    for /f "delims=" %%V in ('npm -v 2^>nul') do echo   npm %%V
    for /f "delims=" %%V in ('node -v 2^>nul') do echo   node %%V
    exit /b 0
)

if exist "%ProgramFiles%\nodejs\npm.cmd" (
    set "PATH=%ProgramFiles%\nodejs;%PATH%"
    "%ProgramFiles%\nodejs\npm.cmd" -v >nul 2>&1
    if !errorlevel!==0 (
        echo   已安装: %ProgramFiles%\nodejs\npm.cmd
        "%ProgramFiles%\nodejs\node.exe" -v
        exit /b 0
    )
)

exit /b 1

:add_node_paths
if exist "%ProgramFiles%\nodejs\" (
    set "PATH=%ProgramFiles%\nodejs;%PATH%"
)
if exist "%APPDATA%\npm\" (
    set "PATH=%APPDATA%\npm;%PATH%"
)
exit /b 0

:refresh_path
for /f "tokens=2*" %%A in ('reg query "HKCU\Environment" /v Path 2^>nul') do set "USER_PATH=%%B"
for /f "tokens=2*" %%A in ('reg query "HKLM\SYSTEM\CurrentControlSet\Control\Session Manager\Environment" /v Path 2^>nul') do set "SYS_PATH=%%B"
if defined USER_PATH set "PATH=!USER_PATH!;!PATH!"
if defined SYS_PATH set "PATH=!SYS_PATH!;!PATH!"
exit /b 0
