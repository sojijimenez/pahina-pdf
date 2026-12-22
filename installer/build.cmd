@echo off
rem Build the installer. Run from anywhere; it works in the project root.
rem Output: dist\PahinaPDF\PahinaPDF.exe and dist\installer\PahinaPDF-Setup-<version>.exe
setlocal
cd /d "%~dp0.."

.venv\Scripts\python tools\get_tessdata.py || goto :fail

rem PyInstaller sometimes cannot delete its old output because a virus scanner is still looking at it: try twice.
call :freeze || (
    echo A file was locked. Waiting 15 seconds and trying once more...
    timeout /t 15 /nobreak >nul
    call :freeze
) || goto :fail

set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=iscc"
for /f "tokens=3" %%v in ('findstr /b "VERSION" ui\app.py') do set "V=%%~v"
set "SETUP=dist\installer\PahinaPDF-Setup-%V%.exe"
"%ISCC%" installer\pahinapdf.iss > build\iscc.txt || (type build\iscc.txt & goto :fail)
rem what is really inside: stops here and deletes the setup file if anything private was packed
.venv\Scripts\python installer\check_setup.py build\iscc.txt "%SETUP%" || goto :fail

echo.
echo Built %SETUP%
exit /b 0

:freeze
if exist build rmdir /s /q build
if exist dist\PahinaPDF rmdir /s /q dist\PahinaPDF
.venv\Scripts\python -m PyInstaller --noconfirm --clean installer\pahinapdf.spec
exit /b %errorlevel%

:fail
echo.
echo BUILD FAILED
exit /b 1
