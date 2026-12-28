$ErrorActionPreference = 'Stop'
$ProjectRoot = $PSScriptRoot
$LogDir = Join-Path $ProjectRoot 'logs'
$LogPath = Join-Path $LogDir 'riparazione-spostamento.log'
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$Message = ''
$PopupType = 0x40

try {
    $SetupPath = Join-Path $ProjectRoot 'setup.ps1'
    if (-not (Test-Path -LiteralPath $SetupPath)) { throw 'setup.ps1 non trovato nella cartella corrente.' }
    "--- Riparazione $(Get-Date -Format 'dd/MM/yyyy HH:mm:ss') ---" | Out-File -LiteralPath $LogPath -Encoding utf8 -Append
    & $SetupPath -SkipModelWarmup -RecreateEnvironment -RepairOnly *>&1 | Out-File -LiteralPath $LogPath -Encoding utf8 -Append
    $Message = "Riparazione completata. Le impostazioni, i modelli e i file sono rimasti nella cartella. Consulta il registro: $LogPath"
} catch {
    $PopupType = 0x10
    $Details = $_.Exception.Message
    try { "ERRORE: $Details" | Out-File -LiteralPath $LogPath -Encoding utf8 -Append } catch { }
    $Message = "Riparazione non completata: $Details`nI file originali sono conservati. Registro: $LogPath"
}

try {
    $Shell = New-Object -ComObject WScript.Shell
    $null = $Shell.Popup($Message, 0, 'Phis · spostamento cartella', $PopupType)
} catch {
    $Message | Out-File -LiteralPath $LogPath -Encoding utf8 -Append
}
