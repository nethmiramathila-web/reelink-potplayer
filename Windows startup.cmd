@echo off
setlocal EnableExtensions DisableDelayedExpansion
title Reelink - Optional Windows startup
pushd "%~dp0" || exit /b 1
echo.
echo  [1] Start Reelink at sign-in for this Windows account
echo  [2] Remove the Reelink startup shortcut
echo  [3] Cancel
echo.
choice /c 123 /n /m "Choose 1, 2 or 3: "
if errorlevel 3 goto end
if errorlevel 2 goto remove
powershell.exe -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; $file=Join-Path ([Environment]::GetFolderPath('Startup')) 'Reelink-PotPlayer.lnk'; $s=(New-Object -ComObject WScript.Shell).CreateShortcut($file); $s.TargetPath=(Resolve-Path -LiteralPath 'Start.cmd').Path; $s.Arguments='--quiet'; $s.WindowStyle=7; $s.WorkingDirectory=(Get-Location).Path; $s.IconLocation=(Resolve-Path -LiteralPath 'app\reel.ico').Path; $s.Save()"
if not errorlevel 1 echo Reelink will start in the tray at your next sign-in.
goto finish
:remove
powershell.exe -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; $file=Join-Path ([Environment]::GetFolderPath('Startup')) 'Reelink-PotPlayer.lnk'; if (Test-Path -LiteralPath $file) { Remove-Item -LiteralPath $file }"
if not errorlevel 1 echo Startup shortcut removed.
:finish
pause
:end
popd
