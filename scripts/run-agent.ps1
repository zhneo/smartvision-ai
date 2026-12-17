<#
.SYNOPSIS
    Запуск SmartVision AI Agent. Все параметры передаются как есть.

.EXAMPLE
    .\scripts\run-agent.ps1                                   # источник из .env
    .\scripts\run-agent.ps1 --source webcam
    .\scripts\run-agent.ps1 --path samples\demo.mp4
    .\scripts\run-agent.ps1 --source rtsp --url "rtsp://user:pass@192.168.1.10:554/stream1"
#>
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$Py = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) { throw "Окружение не установлено. Запустите .\scripts\setup.ps1" }
& $Py -m smartvision_agent run @args
exit $LASTEXITCODE
