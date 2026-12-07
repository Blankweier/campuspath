@echo off
REM ============================================================
REM  CampusPath launcher
REM
REM  Design notes (learned the hard way):
REM  - Keep this file PURE ASCII. Chinese characters break cmd.exe
REM    parsing (UTF-8 multibyte bytes get split by the parser).
REM    All Chinese messages are printed by Python scripts.
REM  - `if errorlevel N` means ">= N", not "== N". Keep exit-code
REM    handling coarse; let Python decide what to repair.
REM  - Use the SAME interpreter for checking and running. Mixing
REM    system Python and venv Python causes "check passed but
REM    runtime failed".
REM  - Prefer `py -3` over `python`: on Windows 10/11 a bare
REM    `python` may hit the Microsoft Store stub and open the Store.
REM ============================================================
setlocal enabledelayedexpansion

cd /d "%~dp0"

echo.
echo ==========================================
echo   CampusPath - starting up
echo ==========================================
echo.

REM ---------- 1. Locate a usable Python ----------
set "BASEPY="

REM Prefer the py launcher: it bypasses the Microsoft Store stub.
py -3 --version >nul 2>&1
if not errorlevel 1 (
    set "BASEPY=py -3"
    goto :python_ok
)

python --version >nul 2>&1
if not errorlevel 1 (
    REM Guard against the WindowsApps stub: it "succeeds" but is fake.
    for /f "tokens=*" %%p in ('python -c "import sys; print(sys.executable)" 2^>nul') do set "PYREAL=%%p"
    echo !PYREAL! | findstr /i "WindowsApps" >nul
    if errorlevel 1 (
        set "BASEPY=python"
        goto :python_ok
    )
    echo.
    echo [ERROR] The "python" on PATH is the Microsoft Store stub.
    echo Install real Python 3.10+ from https://www.python.org/downloads/
    echo and make sure "Add Python to PATH" is checked.
    echo.
    pause
    exit /b 1
)

echo.
echo [ERROR] Python not found.
echo Install Python 3.10+ from https://www.python.org/downloads/
echo IMPORTANT: check "Add Python to PATH" during installation.
echo.
pause
exit /b 1

:python_ok
echo [1/5] Python found: %BASEPY%

REM ---------- 2. Virtual environment ----------
set "PYEXE="
if exist ".venv\Scripts\python.exe" (
    echo [2/5] Using existing virtual environment
    set "PYEXE=.venv\Scripts\python.exe"
) else (
    echo [2/5] Creating virtual environment...
    %BASEPY% -m venv .venv
    if exist ".venv\Scripts\python.exe" (
        set "PYEXE=.venv\Scripts\python.exe"
    )
)

if not defined PYEXE (
    echo       [WARN] venv unavailable, falling back to system Python
    set "PYEXE=%BASEPY%"
)

REM ---------- 3. Dependencies ----------
echo [3/5] Checking dependencies...
"%PYEXE%" -m pip install -q -r requirements.txt
if errorlevel 1 goto :pip_failed
echo       Dependencies ready

REM ---------- 4. Data check ----------
REM check_db.py returns 0 = ok/auto-repaired, 1 = cannot start.
echo [4/5] Checking demo data...
"%PYEXE%" scripts\check_db.py
if errorlevel 1 goto :seed_failed

REM ---------- 5. Port check ----------
echo [5/5] Starting server...
netstat -ano | findstr ":8000 " | findstr LISTENING >nul 2>&1
if not errorlevel 1 (
    echo.
    echo [NOTE] Port 8000 is already in use.
    echo        If the page already opens, just use it.
    echo        Otherwise close the old window, or run with --port 8080.
    echo.
)

echo ==========================================
echo   Ready. Browser will open:
echo   http://127.0.0.1:8000
echo   Press Ctrl+C to stop.
echo ==========================================
echo.

REM Empty title so a path with spaces is not swallowed as the title.
start "" cmd /c "timeout /t 3 >nul & start http://127.0.0.1:8000"

"%PYEXE%" -m uvicorn app.main:app --host 127.0.0.1 --port 8000

echo.
echo Server stopped.
pause
exit /b 0

REM ============================================================
:pip_failed
echo.
echo [ERROR] Failed to install dependencies.
echo Check your network, or try a mirror:
echo   "%PYEXE%" -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
echo.
pause
exit /b 1

:seed_failed
echo.
echo [ERROR] Failed to prepare demo data.
echo Make sure the kb_docs folder exists and contains markdown files.
echo.
pause
exit /b 1
