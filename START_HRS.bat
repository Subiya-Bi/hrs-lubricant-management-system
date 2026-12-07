@echo off
title HRS Lubricants v5
cd /d "%~dp0"
echo.
echo  HRS LUBRICANTS - starting...
echo.
where python >nul 2>nul
if errorlevel 1 goto nopython
echo  Checking Python packages. The first run can take a minute...
python -m pip install -r requirements.txt --quiet --disable-pip-version-check
if exist db_settings.json goto run
python setup.py
if errorlevel 1 goto failed
:run
rem open the browser 3 seconds later, once the server is up
start "" /min cmd /c "timeout /t 3 >nul & start http://127.0.0.1:8003"
python app.py
pause
exit /b 0
:nopython
echo  Python was not found. Install Python 3.10 or newer from python.org
echo  and tick "Add python.exe to PATH" during installation.
pause
exit /b 1
:failed
echo  Setup did not finish. Read the message above, then run START_HRS.bat again.
pause
exit /b 1
