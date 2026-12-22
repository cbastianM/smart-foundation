@echo off
setlocal
cd /d "%~dp0"
title CimentApp - Servidor web

set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"

if not exist "%PYTHON_EXE%" (
    echo Preparando el entorno de Python para CimentApp...
    where.exe py >nul 2>&1
    if errorlevel 1 goto no_python
    py -3 -m venv "%~dp0.venv"
    if errorlevel 1 goto setup_error
)

"%PYTHON_EXE%" -c "import fastapi, uvicorn, numpy, scipy, matplotlib, ezdxf, openpyxl" >nul 2>&1
if errorlevel 1 (
    echo Instalando dependencias. Esto solo es necesario la primera vez...
    "%PYTHON_EXE%" -m pip install -r "%~dp0requirements.txt"
    if errorlevel 1 goto setup_error
)

echo Iniciando CimentApp en http://127.0.0.1:8000 ...
start "" /b powershell.exe -NoProfile -WindowStyle Hidden -Command "$url='http://127.0.0.1:8000'; for($i=0;$i -lt 120;$i++){try{Invoke-WebRequest -UseBasicParsing $url -TimeoutSec 1 | Out-Null; Start-Process $url; exit}catch{Start-Sleep -Milliseconds 500}}"
"%PYTHON_EXE%" "%~dp0main.py"
if errorlevel 1 goto server_error
goto end

:no_python
echo No se encontro Python. Instala Python 3.10 o posterior y vuelve a abrir este archivo.
pause
exit /b 1

:setup_error
echo No se pudo preparar CimentApp. Revisa la instalacion de Python y tu conexion a internet.
pause
exit /b 1

:server_error
echo El servidor se cerro con un error. Revisa los mensajes anteriores.
pause
exit /b 1

:end
endlocal
