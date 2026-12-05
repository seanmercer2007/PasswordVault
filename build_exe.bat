@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 安装打包所需依赖...
py -3 -m pip install -r requirements.txt pyinstaller
echo 开始打包为单个 exe ...
py -3 -m PyInstaller --onefile --noconfirm --name PasswordVault --add-data "web;web" vault_app.py
copy /y author.json dist\author.json
echo.
echo 打包完成：dist\PasswordVault.exe （author.json 需与 exe 放在同一目录，可直接编辑）
pause
