@echo off
chcp 65001 >nul
title Instalador - Monitor de Bateria Controles PS4
echo ========================================================
echo   Instalando Monitor de Bateria - Controles DualShock 4
echo ========================================================
echo.

where python >nul 2>nul
if %errorlevel% neq 0 (
    echo [!] Python nao foi encontrado neste computador.
    echo     Instale o Python em https://www.python.org/downloads/
    echo     ^(Marque a opcao "Add python.exe to PATH" na instalacao^)
    echo.
    pause
    exit /b 1
)

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0instalar.ps1"
echo.
echo Abrindo o pop-up de bateria...
start "" pythonw "%~dp0app.py"
echo.
pause
