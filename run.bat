@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在检查运行环境...
py -3 -c "import cryptography" 2>nul
if errorlevel 1 (
    echo 首次运行：正在安装依赖 cryptography ...
    py -3 -m pip install -r requirements.txt
)
py -3 vault_app.py
pause
