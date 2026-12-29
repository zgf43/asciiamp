@echo off
rem Builds dist\asciiamp.exe, a single file that needs no Python.
setlocal
cd /d "%~dp0"
set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%USERPROFILE%\.venvs\asciiamp\Scripts\python.exe"
set "WORK=%TEMP%\asciiamp-build"
"%PY%" tools\make_icon.py asciiamp.ico || exit /b 1
"%PY%" -m PyInstaller --noconfirm --clean --log-level WARN ^
  --onefile --console --name asciiamp --icon "%CD%\asciiamp.ico" ^
  --paths "%CD%" --collect-submodules textual --collect-data textual ^
  --collect-submodules winrt --collect-binaries winrt ^
  --exclude-module tkinter --exclude-module pytest ^
  --workpath "%WORK%" --specpath "%WORK%" --distpath "%CD%\dist" ^
  asciiamp\__main__.py || exit /b 1
echo Built %CD%\dist\asciiamp.exe
