$ErrorActionPreference = 'Stop'
$ProjectRoot = $PSScriptRoot
$PSNativeCommandUseErrorActionPreference = $false
$TemporaryBasesPath = Join-Path $ProjectRoot 'models\temporary-ollama-bases.txt'
$ManagedModelPath = Join-Path $ProjectRoot 'models\managed-ollama-model.txt'
$ManagedModelsPath = Join-Path $ProjectRoot 'models\managed-ollama-models.txt'
$ShortcutMarkerPath = Join-Path $ProjectRoot 'models\managed-desktop-shortcut.txt'
if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) {
    Write-Warning 'Ollama CLI non trovato. Rimuovi manualmente il modello Phis indicato nei marker prima di eliminare questa cartella.'
    exit 1
}
if (-not (Test-Path -LiteralPath $ManagedModelPath) -and -not (Test-Path -LiteralPath $ManagedModelsPath)) {
    throw 'Cartella senza marker di proprietà Phis. Nessun modello Ollama è stato rimosso.'
}
function Test-OllamaModel([string]$Name) {
    $TagResponse = Invoke-RestMethod -Uri 'http://localhost:11434/api/tags' -TimeoutSec 5
    $LatestName = if ($Name.Contains(':')) { $Name } else { "${Name}:latest" }
    foreach ($Entry in @($TagResponse.models)) {
        if ($Entry.name -eq $Name -or $Entry.model -eq $Name -or
            $Entry.name -eq $LatestName -or $Entry.model -eq $LatestName) { return $true }
    }
    return $false
}
$ManagedNames = @()
if (Test-Path -LiteralPath $ManagedModelPath) { $ManagedNames += (Get-Content -LiteralPath $ManagedModelPath -Raw).Trim() }
if (Test-Path -LiteralPath $ManagedModelsPath) { $ManagedNames += Get-Content -LiteralPath $ManagedModelsPath | Where-Object { $_.Trim() } }
$ManagedNames = @($ManagedNames | Where-Object { $_ } | Sort-Object -Unique)
function Test-PhisManagedName([string]$Name) {
    return $Name -in @('phis-uncensored', 'phis-uncensored:latest')
}
foreach ($ManagedName in $ManagedNames) {
    if (-not (Test-PhisManagedName $ManagedName)) {
        throw "Tag non riconosciuto nei marker: $ManagedName. Nessun modello è stato rimosso."
    }
}
foreach ($ManagedName in $ManagedNames) {
    if (Test-OllamaModel $ManagedName) {
        & ollama rm $ManagedName 2>&1 | Out-Host
        if ($LASTEXITCODE -ne 0) { throw "Rimozione del modello Phis $ManagedName fallita. La cartella non è stata modificata." }
    }
}
if (Test-Path -LiteralPath $TemporaryBasesPath) {
    Write-Warning 'I tag base temporanei non vengono rimossi automaticamente. Controlla il marker prima della rimozione manuale.'
}
Remove-Item -LiteralPath $ManagedModelPath, $ManagedModelsPath -Force -ErrorAction SilentlyContinue
if (Test-Path -LiteralPath $ShortcutMarkerPath) {
    $ShortcutPath = (Get-Content -LiteralPath $ShortcutMarkerPath -Raw).Trim()
    if ($ShortcutPath -and (Test-Path -LiteralPath $ShortcutPath)) {
        try {
            $ExpectedPythonw = Join-Path $ProjectRoot '.venv\Scripts\pythonw.exe'
            $WshShell = New-Object -ComObject WScript.Shell
            $Shortcut = $WshShell.CreateShortcut($ShortcutPath)
            if ([IO.Path]::GetFullPath($Shortcut.TargetPath) -eq [IO.Path]::GetFullPath($ExpectedPythonw)) {
                Remove-Item -LiteralPath $ShortcutPath -Force
                Write-Host "Collegamento Desktop rimosso: $ShortcutPath"
            } else {
                Write-Warning "Il collegamento è stato modificato e non è stato rimosso: $ShortcutPath"
            }
        } catch { Write-Warning "Impossibile rimuovere il collegamento Desktop: $_" }
    }
    Remove-Item -LiteralPath $ShortcutMarkerPath -Force -ErrorAction SilentlyContinue
}
Write-Host "Modelli Phis gestiti rimossi da Ollama: $($ManagedNames -join ', ')"
Write-Host "Ora puoi eliminare la sola cartella phis-local: $ProjectRoot"

