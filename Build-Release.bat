@echo off
setlocal
cd /d "%~dp0"

for /f "delims=" %%B in ('git branch --show-current') do set "BRANCH=%%B"
if not "%BRANCH%"=="master" (
  echo Release publishing is allowed only from the merged master branch.
  exit /b 1
)

for /f "delims=" %%S in ('git status --porcelain') do set "DIRTY=1"
if defined DIRTY (
  echo Commit or discard all changes before making a release.
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Create the project virtual environment first: python -m venv .venv
  exit /b 1
)

set "BASE="
for /f "delims=" %%V in ('gh release list --repo WarBringerLT/OpenCode-Stats --limit 1 --json tagName --jq ".[0].tagName" 2^>nul') do set "BASE=%%V"
if "%BASE%"=="null" set "BASE="
if not defined BASE (
  for /f "usebackq delims=" %%V in ("VERSION") do set "BASE=%%V"
)
for /f "delims=" %%V in ('".venv\Scripts\python.exe" scripts\next_version.py --from-version "%BASE%"') do set "VERSION=%%V"
if not defined VERSION (
  echo Could not determine the next version.
  exit /b 1
)

echo.
echo Ready to publish OpenCode Stats v%VERSION% from clean master.
choice /C YN /M "Build and publish this release"
if errorlevel 2 exit /b 0

".venv\Scripts\python.exe" scripts\release.py "%VERSION%"
if errorlevel 1 exit /b 1
gh release create "v%VERSION%" "dist\OpenCode-Stats_%VERSION%.zip" --repo WarBringerLT/OpenCode-Stats --title "OpenCode Stats v%VERSION%" --generate-notes --target master
if errorlevel 1 (
  echo Release upload failed. The ZIP is still available in dist.
  exit /b 1
)
echo Published GitHub release v%VERSION%.
pause
