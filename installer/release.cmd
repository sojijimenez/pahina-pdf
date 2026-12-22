@echo off
rem Publish the version in ui\app.py to the public repo sojijimenez/pahina-pdf.
rem Before running: bump VERSION in ui\app.py and AppVersion in installer\pahinapdf.iss, commit, run installer\build.cmd.
rem It copies the COMMITTED source (HEAD, without AGENTS.md, .claude and _working) to _working\public-repo, pushes it,
rem then makes a GitHub release holding the setup file and latest.json (the file the program's update check reads).
setlocal
cd /d "%~dp0.."

for /f "tokens=3" %%v in ('findstr /b "VERSION" ui\app.py') do set "V=%%~v"
set "SETUP=dist\installer\PahinaPDF-Setup-%V%.exe"
if not exist "%SETUP%" (echo Missing %SETUP%: run installer\build.cmd first. & exit /b 1)

set "PUB=_working\public-repo"
if not exist "%PUB%\.git" git clone https://github.com/sojijimenez/pahina-pdf.git "%PUB%" || exit /b 1
for /d %%d in ("%PUB%\*") do rmdir /s /q "%%d"
del /q "%PUB%\*" 2>nul
rem run from the repo root: inside a subfolder git archive leaves everything out
git -C ..\.. archive "HEAD:Apps/PDF Reader" | tar -x -C "%PUB%" || exit /b 1
if not exist "%PUB%\ui\app.py" (echo The source copy is empty. & exit /b 1)
for %%d in (.claude _working) do if exist "%PUB%\%%d" rmdir /s /q "%PUB%\%%d"
del /q "%PUB%\AGENTS.md" 2>nul

if not exist "%PUB%\.git" (echo %PUB% has no .git: delete the folder and run again. & exit /b 1)
pushd "%PUB%"
git add -A
git diff --cached --quiet || git commit -q -m "Pahina PDF %V%"
git push -u origin HEAD || exit /b 1
popd

> dist\installer\latest.json echo {"version": "%V%"}
gh release create v%V% "%SETUP%" dist\installer\latest.json --repo sojijimenez/pahina-pdf --title "Pahina PDF %V%" --notes "Setup file: PahinaPDF-Setup-%V%.exe. Windows may warn because the program is not code-signed: More info, then Run anyway." || exit /b 1
echo Released v%V%
