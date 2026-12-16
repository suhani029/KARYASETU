@echo off
cd /d "%~dp0"
title KARYASETU - Government Office Productivity System

echo ========================================
echo          KARYASETU STARTUP
echo ========================================

if not exist .env (
  copy .env.example .env >nul
  echo Created .env. Please enter your MySQL password in .env, save it, and run start.bat again.
  notepad .env
  pause
  exit /b 0
)

echo [1/3] Checking required Python packages...
py -c "import flask, flask_login, mysql.connector, reportlab, openpyxl, dotenv"
if errorlevel 1 (
  echo Required Python packages are missing. Install them before going offline using: py -m pip install -r requirements.txt
  goto error
)

echo [2/3] Checking database and creating/upgrading tables...
py setup.py
if errorlevel 1 goto error

echo [3/3] Starting KARYASETU...
echo Open http://127.0.0.1:5000 in your browser.
py app.py
goto end

:error
echo.
echo Startup failed. Check that MySQL Server is installed and running, and DB settings in .env are correct.
pause
:end
