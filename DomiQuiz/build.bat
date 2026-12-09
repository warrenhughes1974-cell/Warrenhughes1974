@echo off
setlocal EnableExtensions
cd /d "%~dp0"

set "PYCMD="
py -3 --version >nul 2>&1
if not errorlevel 1 set "PYCMD=py -3"
if not defined PYCMD (
    python --version >nul 2>&1
    if not errorlevel 1 set "PYCMD=python"
)
if not defined PYCMD (
    echo Python was not found.
    echo Install Python 3.10 or newer from https://www.python.org/downloads/
    echo Then open a new Command Prompt and make sure "py -3" or "python" works.
    pause
    exit /b 1
)

echo Using %PYCMD%
%PYCMD% -m pip install -r requirements.txt
if errorlevel 1 (
    echo.
    echo pip install failed.
    pause
    exit /b 1
)

%PYCMD% -m PyInstaller --onefile --noconsole --name "Domi Quiz" --add-data "question_bank.json;." domi_quiz.py
if errorlevel 1 (
    echo.
    echo PyInstaller build failed.
    pause
    exit /b 1
)

if not exist "dist\Domi Quiz.exe" (
    echo The build did not produce dist\Domi Quiz.exe
    pause
    exit /b 1
)

set "DESKTOP="
for /f "delims=" %%D in ('powershell -NoProfile -Command "[Environment]::GetFolderPath('Desktop')"') do set "DESKTOP=%%D"
if not defined DESKTOP (
    echo Could not find the Desktop folder.
    pause
    exit /b 1
)

copy /Y "dist\Domi Quiz.exe" "%DESKTOP%\Domi Quiz.exe"
if errorlevel 1 (
    echo Could not copy the app to the Desktop.
    pause
    exit /b 1
)

if exist build rmdir /s /q build
if exist "Domi Quiz.spec" del /f /q "Domi Quiz.spec"

echo.
echo Domi Quiz was built and copied to:
echo %DESKTOP%\Domi Quiz.exe
pause
exit /b 0
