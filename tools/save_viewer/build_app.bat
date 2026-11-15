@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 打包 CDDA-Breeze 存档查看器

set "PYEXE=python"
where %PYEXE% >nul 2>nul || set "PYEXE=py"
where %PYEXE% >nul 2>nul
if errorlevel 1 (
  echo 未找到 Python 3，请先安装 Python 3 并加入 PATH。
  pause
  exit /b 1
)

echo [1/7] 检查 / 安装 PyQt5 与 PyInstaller ...
%PYEXE% -m pip install --disable-pip-version-check PyQt5 PyInstaller
if errorlevel 1 goto FAIL

echo [2/7] 生成静态游戏数据（蓝图 / 任务 / 物品名）...
if exist "..\..\data\json\recipes\basecamps" (
  %PYEXE% gen_camp_data.py
) else (
  echo   未找到仓库 data 目录，沿用已有的 camp_data.json
)
if not exist "camp_data.json" (
  echo   错误：缺少 camp_data.json，请把本目录放回仓库或手动运行 gen_camp_data.py
  goto FAIL
)

echo [3/7] 生成中文翻译词典（lang/po/zh_CN.po + lang/mo + 内部 id）...
if exist "..\..\lang\po\zh_CN.po" (
  %PYEXE% gen_translations.py
) else (
  echo   未找到仓库翻译文件，沿用已有的 translations.json
)
if not exist "translations.json" (
  echo   错误：缺少 translations.json，请把本目录放回仓库或手动运行 gen_translations.py
  goto FAIL
)

echo [4/7] 生成地图符号表（地形 / 家具 / 大地图地形 的符号与颜色）...
if exist "..\..\data\json" (
  %PYEXE% gen_map_symbols.py
) else (
  echo   未找到仓库 data 目录，沿用已有的 map_symbols.json
)
if not exist "map_symbols.json" (
  echo   错误：缺少 map_symbols.json，地图页会退化成纯色块
)

echo [5/7] 生成应用图标 ...
%PYEXE% app.py --make-ico app.ico
if errorlevel 1 goto FAIL

echo [6/7] PyInstaller 打包（单文件、无控制台窗口）...
%PYEXE% -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name CDDA_Save_Viewer --icon app.ico ^
  --add-data "camp_data.json;." ^
  --add-data "translations.json;." ^
  --add-data "map_symbols.json;." ^
  --hidden-import save_model --hidden-import map_index --hidden-import map_reset ^
  --exclude-module tkinter --exclude-module matplotlib --exclude-module numpy ^
  app.py
if errorlevel 1 goto FAIL

echo.
echo [7/7] 打包完成。
echo   产物: %~dp0dist\CDDA_Save_Viewer.exe
echo   双击 start_save_viewer.bat 会优先启动这个 exe。
echo.
pause
exit /b 0

:FAIL
echo.
echo 打包失败，请把上面的报错内容发给我。
pause
exit /b 1
