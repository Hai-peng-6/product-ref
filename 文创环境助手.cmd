@echo off
setlocal
set "WS_PS=pwsh.exe"
where pwsh.exe >nul 2>nul
if errorlevel 1 (
  set "WS_PS=powershell.exe"
  for /f "usebackq delims=" %%i in (`powershell.exe -NoProfile -Command "Get-AppxPackage -Name OpenAI.CodexPrimaryRuntime* -ErrorAction SilentlyContinue ^| Sort-Object Version -Descending ^| Select-Object -First 1 -ExpandProperty InstallLocation"`) do if exist "%%i\dependencies\native\powershell\pwsh.exe" set "WS_PS=%%i\dependencies\native\powershell\pwsh.exe"
)
"%WS_PS%" -NoProfile -File "%~dp0plugins\product-ref\skills\wenchuang-environment\scripts\wizard.ps1"
pause
