@echo off
chcp 65001 >nul
cd /d "%~dp0"
title CDDA-Breeze 存档查看器

rem 优先启动已打包的 exe；没打包就用源码跑（自动装 PyQt5）。
if exist "dist\CDDA_Save_Viewer.exe" (
  echo 正在启动 CDDA_Save_Viewer.exe ...
  start "" "dist\CDDA_Save_Viewer.exe" %*
  exit /b 0
)

set "PYEXE="
where python >nul 2>nul && set "PYEXE=python"
if not defined PYEXE (where py >nul 2>nul && set "PYEXE=py")
if not defined PYEXE (
  echo 未找到 Python 3。请先安装 Python 3 并加入 PATH，或先运行 build_app.bat 打包成 exe。
  pause
  exit /b 1
)

%PYEXE% -c "import PyQt5" >nul 2>nul
if errorlevel 1 (
  echo 首次运行，正在安装 PyQt5 ...
  %PYEXE% -m pip install --disable-pip-version-check PyQt5
)

rem 源码模式下按需生成静态数据与中文字典（exe 已内置，不需要）
if not exist "camp_data.json" if exist "..\..\data\json" %PYEXE% gen_camp_data.py
if not exist "translations.json" if exist "..\..\lang\po\zh_CN.po" %PYEXE% gen_translations.py
if not exist "map_symbols.json" if exist "..\..\data\json" %PYEXE% gen_map_symbols.py

echo 正在启动桌面界面（关闭窗口即退出）...
%PYEXE% app.py %*
if errorlevel 1 (
  echo.
  echo 启动失败，请把上面的报错内容发给我。
  pause
)
