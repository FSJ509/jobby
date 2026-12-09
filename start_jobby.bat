@echo off
rem Starts Jobby. Double-click this file.
cd /d "%~dp0"
where pythonw >nul 2>nul && (start "" pythonw app.py & exit /b 0)
where python >nul 2>nul && (start "" python app.py & exit /b 0)
where py >nul 2>nul && (start "" py -3 app.py & exit /b 0)
echo Python is not installed (or is not on your PATH).
echo 1. Download Python 3.9 or newer from https://www.python.org/downloads/
echo 2. In the installer, tick "Add python.exe to PATH", then click Install.
echo 3. Double-click this file again.
pause
