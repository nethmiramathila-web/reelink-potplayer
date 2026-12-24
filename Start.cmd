@echo off
setlocal EnableExtensions DisableDelayedExpansion
title Reelink - PotPlayer for Discord
pushd "%~dp0" || exit /b 1
if not exist "app\app.py" goto missing
if not exist "app\launch.py" goto missing
set "mode="
if /i "%~1"=="--quiet" set "mode=--quiet"
set "PYLAUNCHER_ALLOW_INSTALL="
set "PYLAUNCHER_ALWAYS_INSTALL="
set "primary=3.14.11"
set "secondary=3.13.12"
set "hash1=52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"
set "hash2=76f238f606250c87c6beac75dccd35ee99070a13490555936abb6cb64ecce3d0"
echo Checking for Python 3.10 or newer ...

rem Reuse a portable interpreter or an existing system install.
for %%R in (runtime runtime-%primary% runtime-%secondary%) do (
  if exist "%%R\python.exe" (
    "%%R\python.exe" -I "app\launch.py" %mode%
    if not errorlevel 1 goto success
  )
)
where.exe py.exe >nul 2>&1
if errorlevel 1 goto pathsearch
py.exe -0p 2>nul | findstr.exe /i /l /c:"python.exe" >nul
if errorlevel 1 goto pathsearch
py.exe -3 -I "app\launch.py" %mode%
if not errorlevel 1 goto success

:pathsearch
rem Ignore the Windows Store redirect stub.
for /f "delims=" %%P in ('where.exe python.exe 2^>nul ^| findstr.exe /i /v /l /c:"\Microsoft\WindowsApps"') do (
  "%%P" -I "app\launch.py" %mode%
  if not errorlevel 1 goto success
)
for %%V in (315 314 313 312 311 310) do (
  for %%D in ("%LOCALAPPDATA%\Programs\Python\Python%%V" "%ProgramFiles%\Python%%V") do (
    if exist "%%~D\python.exe" (
      "%%~D\python.exe" -I "app\launch.py" %mode%
      if not errorlevel 1 goto success
    )
  )
)

rem Local, unextracted Python ZIPs are also accepted. Always verify first.
if exist "python-%primary%-embed-amd64.zip" (
  call :prepare %primary% %hash1% local
  if not errorlevel 1 goto success
)
if exist "python-%secondary%-embed-amd64.zip" (
  call :prepare %secondary% %hash2% local
  if not errorlevel 1 goto success
)
if not exist "%SystemRoot%\System32\curl.exe" goto manual
echo Getting the portable Python runtime from python.org using Windows curl ...
call :prepare %primary% %hash1% online
if not errorlevel 1 goto success
echo Trying the second supported Python release ...
call :prepare %secondary% %hash2% online
if not errorlevel 1 goto success
goto manual

:prepare
set "ver=%~1"
set "expected=%~2"
set "package=python-%ver%-embed-amd64.zip"
set "archive=%package%"
set "target=runtime-%ver%"
if exist "%target%" goto partial
if /i "%~3"=="local" goto unpack
set "archive=reelink-%RANDOM%-%RANDOM%.zip"
if exist "%archive%" exit /b 1
"%SystemRoot%\System32\curl.exe" -q --http1.1 --fail --show-error --location --proto "=https" --proto-redir "=https" --connect-timeout 10 --max-time 65 --output "%archive%" "https://www.python.org/ftp/python/%ver%/%package%"
if errorlevel 1 goto downloadfailed

:unpack
echo Verifying and extracting %package% ...
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; $z=(Resolve-Path -LiteralPath $env:archive).Path; if ((Get-FileHash -LiteralPath $z -Algorithm SHA256).Hash -ne $env:expected) { throw 'The download failed its SHA-256 check. It will not be run.' }; Add-Type -AssemblyName System.IO.Compression.FileSystem; $tmp=Join-Path (Get-Location) ([Guid]::NewGuid().ToString('N')); try { [IO.Compression.ZipFile]::ExtractToDirectory($z,$tmp); if (!(Test-Path -LiteralPath (Join-Path $tmp 'python.exe'))) { throw 'Missing interpreter.' }; [IO.Directory]::Move($tmp,(Join-Path (Get-Location) $env:target)) } finally { if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Recurse -Force } }"
if errorlevel 1 goto downloadfailed
if /i "%~3"=="online" del /q "%archive%" >nul 2>&1
"%target%\python.exe" -I "app\launch.py" %mode%
exit /b %errorlevel%

:partial
echo An incomplete %target% directory exists. Try extracting Reelink to a new folder.
exit /b 1
:downloadfailed
if /i "%~3"=="online" if exist "%archive%" del /q "%archive%" >nul 2>&1
exit /b 1

:manual
echo.
echo Automatic setup failed. Download this ZIP in your browser:
echo https://www.python.org/ftp/python/%secondary%/python-%secondary%-embed-amd64.zip
echo Save that ZIP beside Start.cmd without extracting it, then run Start.cmd again.
echo Or install Python 3.10 or newer from python.org and reopen Start.cmd.
goto help
:missing
echo Extract the entire new Reelink ZIP to a folder before launching it.
:help
pause
popd
exit /b 1
:success
popd
exit /b 0
