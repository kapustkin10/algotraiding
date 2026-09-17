@echo off
setlocal
cd /d "%~dp0"
echo [1/3] Creating virtual environment...
if not exist ".venv\Scripts\python.exe" (
    py -3.13 -m venv .venv
    if errorlevel 1 (
        echo Failed with Python 3.13. Trying default Python...
        python -m venv .venv
        if errorlevel 1 goto :fail
    )
)
echo [2/3] Installing exact dependencies...
.venv\Scripts\python.exe -m pip install --upgrade pip
if errorlevel 1 goto :fail
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto :fail
echo [3/3] Checking imports...
.venv\Scripts\python.exe -c "import telegram, pybit, pandas, numpy, openai, httpx; print('OK: environment ready')"
if errorlevel 1 goto :fail
echo.
echo Setup complete. Start with start.bat
goto :end
:fail
echo.
echo SETUP FAILED. Read the error above.
pause
exit /b 1
:end
pause
