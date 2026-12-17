<#
.SYNOPSIS
    Установка SmartVision AI на Windows: виртуальное окружение, torch, зависимости, .env.

.EXAMPLE
    .\scripts\setup.ps1          # CPU (по умолчанию)
    .\scripts\setup.ps1 -Gpu     # видеокарта NVIDIA (CUDA-сборка torch, ~2.5 ГБ)
#>
param(
    [switch]$Gpu,
    [string]$Python = "3.13"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

if ($Root -match 'OneDrive') {
    Write-Warning "Проект лежит в OneDrive: $Root"
    Write-Warning "OneDrive будет синхронизировать окружение (~1 ГБ) и снимки людей. Рекомендуется C:\dev\smartvision-ai"
}

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "==> Создаю виртуальное окружение (Python $Python)"
    py "-$Python" -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "Не найден Python $Python. Установите его с python.org (галочка 'Add to PATH')." }
}
$Py = Join-Path $Root ".venv\Scripts\python.exe"

& $Py -m pip install --upgrade pip --quiet

if ($Gpu) {
    Write-Host "==> Устанавливаю torch с поддержкой CUDA"
    & $Py -m pip install --upgrade torch torchvision --index-url https://download.pytorch.org/whl/cu128
} else {
    Write-Host "==> Устанавливаю torch (CPU)"
    & $Py -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu --quiet
}
if ($LASTEXITCODE -ne 0) { throw "Не удалось установить torch" }

Write-Host "==> Устанавливаю SmartVision AI и зависимости"
& $Py -m pip install -r requirements.txt --quiet
if ($LASTEXITCODE -ne 0) { throw "Не удалось установить зависимости" }

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "==> Создан .env из .env.example — отредактируйте его под себя"
}

New-Item -ItemType Directory -Force models, samples, data | Out-Null

Write-Host "==> Подготовка Backend: база данных, токен администратора, демо-магазин, ключ Agent"
& $Py -m smartvision_backend bootstrap-local
if ($LASTEXITCODE -ne 0) { throw "Не удалось подготовить Backend" }

Write-Host "==> Проверка окружения"
& $Py -m smartvision_agent check
