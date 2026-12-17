<#
.SYNOPSIS
    Запуск SmartVision AI Backend (http://127.0.0.1:8000, документация: /docs).

.EXAMPLE
    .\scripts\run-backend.ps1
    .\scripts\run-backend.ps1 --host 0.0.0.0     # доступен из локальной сети
#>
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$Py = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) { throw "Окружение не установлено. Запустите .\scripts\setup.ps1" }
& $Py -m smartvision_backend serve @args
exit $LASTEXITCODE
