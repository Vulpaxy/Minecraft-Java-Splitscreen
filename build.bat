@echo off
rem Builds "dist\MC Splitscreen.exe" (one file, no console window), including the agent jar.
rem PyInstaller's scratch files go to %TEMP% so OneDrive syncing can't lock them.
cd /d "%~dp0"
set WORK=%TEMP%\mcsplit_build
python tools\build_agent.py || goto :err
python -m pip install -r requirements.txt pyinstaller || goto :err
python -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name "MC Splitscreen" ^
  --workpath "%WORK%" --specpath "%WORK%" --distpath "%~dp0dist" ^
  --icon "%~dp0assets\icon.ico" ^
  --add-data "%~dp0assets\icon.ico;." ^
  --add-data "%~dp0mcsplit\data\mcsplit-agent.jar;data" ^
  --exclude-module numpy ^
  "%~dp0MC Splitscreen.pyw" || goto :err
echo.
echo Built: dist\MC Splitscreen.exe
goto :eof
:err
echo Build failed.
exit /b 1
