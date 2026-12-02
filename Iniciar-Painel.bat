@echo off
setlocal
cd /d "%~dp0"
py -3 -c "import sys; sys.exit(sys.version_info < (3,9))" >nul 2>&1
if not errorlevel 1 (
  py -3 iniciar.py
  goto fim
)
python -c "import sys; sys.exit(sys.version_info < (3,9))" >nul 2>&1
if not errorlevel 1 (
  python iniciar.py
  goto fim
)
echo Instale o Python 3.9 ou mais recente. Veja LEIA-ME.txt.
:fim
pause
