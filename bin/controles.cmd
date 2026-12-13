@echo off
setlocal
set "APP_DIR=%~dp0.."
if "%~1"=="" (
    start "" pythonw "%APP_DIR%\app.py"
) else (
    python "%APP_DIR%\app.py" %*
)
