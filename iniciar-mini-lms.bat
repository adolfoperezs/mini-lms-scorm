@echo off
rem Inicia el mini-LMS y lo abre en el navegador. Cierre esta ventana para detenerlo.
cd /d "%~dp0"
where python >nul 2>nul || (
  echo No se encontro Python. Instalelo desde https://www.python.org/downloads/ y vuelva a intentar.
  pause
  exit /b 1
)
python serve.py --abrir
pause
