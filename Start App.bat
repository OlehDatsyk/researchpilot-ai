@echo off
REM ResearchPilot AI - one-click local start for Windows.
REM Requires Python 3.12+ and Node.js 20+ on PATH. Uses SQLite; no API keys needed to start.
setlocal
cd /d "%~dp0"

where python >nul 2>nul || (echo Python 3.12+ is required: https://www.python.org/downloads/ & pause & exit /b 1)
where npm >nul 2>nul || (echo Node.js 20+ is required: https://nodejs.org/ & pause & exit /b 1)

if not exist ".env" (
  echo Creating .env from .env.example with a random JWT secret...
  copy /y ".env.example" ".env" >nul
  for /f "delims=" %%s in ('python -c "import secrets; print(secrets.token_urlsafe(48))"') do set "RP_SECRET=%%s"
  python -c "import os,pathlib;p=pathlib.Path('.env');p.write_text(p.read_text(encoding='utf-8').replace('JWT_SECRET_KEY=replace-with-a-long-random-value','JWT_SECRET_KEY='+os.environ['RP_SECRET']),encoding='utf-8')"
)

cd backend
if not exist ".venv\Scripts\python.exe" (
  echo Creating Python virtual environment...
  python -m venv .venv || goto :fail
)
echo Installing backend dependencies...
".venv\Scripts\python.exe" -m pip install --quiet --upgrade pip
".venv\Scripts\python.exe" -m pip install --quiet -e . || goto :fail

cd ..\frontend
if not exist "node_modules" (
  echo Installing frontend dependencies...
  call npm ci --no-audit --no-fund || goto :fail
)
echo Building frontend...
call npm run build || goto :fail

cd ..\backend
echo Applying database migrations...
".venv\Scripts\alembic.exe" upgrade head || goto :fail

echo.
echo ResearchPilot AI is starting at http://127.0.0.1:8000  (press Ctrl+C to stop)
start "" "http://127.0.0.1:8000"
".venv\Scripts\python.exe" -m uvicorn app.main:get_app --factory --host 127.0.0.1 --port 8000
goto :eof

:fail
echo.
echo Startup failed - see the messages above.
pause
exit /b 1
