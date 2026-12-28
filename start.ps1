$ErrorActionPreference = 'Stop'
$ProjectRoot = $PSScriptRoot
$Python = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $Python)) { throw 'Ambiente .venv non trovato. Esegui prima .\setup.ps1.' }
$env:HF_HOME = Join-Path $ProjectRoot 'models\huggingface'
$env:HUGGINGFACE_HUB_CACHE = Join-Path $env:HF_HOME 'hub'
$env:TRANSFORMERS_CACHE = Join-Path $env:HF_HOME 'transformers'
$env:TORCH_HOME = Join-Path $ProjectRoot 'models\torch'
$env:PIP_CACHE_DIR = Join-Path $ProjectRoot '.cache\pip'
$env:HF_HUB_DISABLE_TELEMETRY = '1'
$env:DO_NOT_TRACK = '1'
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUTF8 = '1'
$StopFile = Join-Path $ProjectRoot '.runtime\stop.requested'
Remove-Item -LiteralPath $StopFile -Force -ErrorAction SilentlyContinue
& $Python -c 'import config, psutil, pyperclip, numpy, sounddevice, torch, faster_whisper, silero_vad, piper_tts'
if ($LASTEXITCODE -ne 0) { throw 'Dipendenze mancanti o setup incompleto. Rilancia .\setup.ps1 e attendi il messaggio Installazione completata.' }
Push-Location $ProjectRoot
try {
    & $Python 'main.py'
    if ($LASTEXITCODE -ne 0) { throw "Phis terminato con exit code $LASTEXITCODE." }
} finally {
    Pop-Location
}

