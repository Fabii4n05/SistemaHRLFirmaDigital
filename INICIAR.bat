@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === HRL Digital - Historia clinica con firma digital (DNIe) ===
if not exist ".venv\Scripts\python.exe" (
  echo Creando entorno virtual...
  py -3.12 -m venv .venv 2>nul || py -3 -m venv .venv 2>nul || python -m venv .venv
)
call ".venv\Scripts\activate.bat"
echo Instalando dependencias (la primera vez tarda unos minutos)...
python -m pip install -q -r requirements.txt
if not exist ".env" copy ".env.example" ".env" >nul
findstr /r /c:"^DNI_API_TOKEN=..*" /c:"^RENIEC_API_TOKEN=..*" ".env" >nul
if errorlevel 1 (
  echo.
  echo La consulta de DNI no tiene token: sin el no se pueden completar los datos de ningun DNI.
  choice /c SN /m "Desea configurar ahora la API de DNI"
  if not errorlevel 2 python configurar_api_dni.py
)
python seed.py --pausar
if errorlevel 1 ( pause & exit /b 1 )
start "" cmd /c "timeout /t 3 >nul & start http://127.0.0.1:5000"
python app.py
pause
