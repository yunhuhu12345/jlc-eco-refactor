@echo off
chcp 65001 >nul
setlocal
set "PYTHONUTF8=1"
py -3 -c "import sys; sys.exit(sys.version_info < (3,10))" >nul 2>&1
if not errorlevel 1 (
    set "runner=py -3"
    goto start
)
python -c "import sys; sys.exit(sys.version_info < (3,10))" >nul 2>&1
if not errorlevel 1 (
    set "runner=python"
    goto start
)
echo 未找到 Python 3.10 或更高版本。请从官网安装 Windows 版 Python：
echo https://www.python.org/downloads/windows/
echo 安装时勾选 Add Python to PATH，然后重新双击启动器。
pause
exit /b 1

:start
if /i "%~1"=="--demo" (
    echo 正在载入寸金只读演示，请保持此窗口打开…
    %runner% -B "%~dp0cunjin.py" --demo
) else if "%~1"=="" (
    echo 正在连接嘉立创 EDA Pro，请保持此窗口打开…
    %runner% -B "%~dp0cunjin.py"
) else (
    %runner% -B "%~dp0cunjin.py" "%~f1"
)
if errorlevel 1 (
    echo 启动或运行失败，请查看上方提示。
    pause
    exit /b 1
)
