@echo off
rem Builds dist\asciiamp.exe and dist\asciiamp-visualizer.exe. They need no Python.
setlocal
cd /d "%~dp0"
set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%USERPROFILE%\.venvs\asciiamp\Scripts\python.exe"
set "WORK=%TEMP%\asciiamp-build"
"%PY%" tools\make_icon.py asciiamp.ico || exit /b 1
call :build asciiamp __main__ || exit /b 1
call :build asciiamp-visualizer standalone || exit /b 1
exit /b 0

:build
"%PY%" -m PyInstaller --noconfirm --clean --log-level WARN ^
  --onefile --console --name %1 --icon "%CD%\asciiamp.ico" ^
  --paths "%CD%" --collect-submodules textual --collect-data textual ^
  --collect-submodules winrt --collect-binaries winrt ^
  --exclude-module tkinter --exclude-module pytest ^
  --workpath "%WORK%" --specpath "%WORK%" --distpath "%CD%\dist" ^
  asciiamp\%2.py || exit /b 1
echo Built %CD%\dist\%1.exe
