@echo off
rem Abre o menu do instalador (instalar.py). Nada e feito antes de voce ver o plano e dizer sim.
chcp 65001 >nul
where py >nul 2>nul
if errorlevel 1 (
    echo Falta o Python neste computador. Instale o Python 3.13 por python.org e abra este arquivo de novo.
    pause
    exit /b 1
)
py -3 "%~dp0instalar.py" %*
pause
