@echo off
rem Starts asciiamp:  play "C:\path\to\music"
setlocal
set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%USERPROFILE%\.venvs\asciiamp\Scripts\python.exe"
if not exist "%PY%" (
  echo The libraries are not installed yet. See "Install" in README.md.
  exit /b 1
)
set "PYTHONPATH=%~dp0."
"%PY%" -m asciiamp %*
