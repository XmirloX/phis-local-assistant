param(
    [switch]$SkipModelWarmup,
    [switch]$SkipCudaRuntime,
    [switch]$RecreateEnvironment,
    [switch]$RepairOnly
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$ProjectRoot = $PSScriptRoot
$Venv = Join-Path $ProjectRoot '.venv'
$Python = Join-Path $Venv 'Scripts\python.exe'
$Models = Join-Path $ProjectRoot 'models'
$PiperDir = Join-Path $Models 'piper'
$TemporaryBasesPath = Join-Path $Models 'temporary-ollama-bases.txt'
$ManagedModelPath = Join-Path $Models 'managed-ollama-model.txt'
$ManagedModelsPath = Join-Path $Models 'managed-ollama-models.txt'
$ShortcutMarkerPath = Join-Path $Models 'managed-desktop-shortcut.txt'

New-Item -ItemType Directory -Force -Path $Models, $PiperDir, (Join-Path $Models 'huggingface'), (Join-Path $Models 'torch'), (Join-Path $Models 'whisper'), (Join-Path $ProjectRoot '.cache\pip') | Out-Null
$env:HF_HOME = Join-Path $Models 'huggingface'
$env:HUGGINGFACE_HUB_CACHE = Join-Path $env:HF_HOME 'hub'
$env:TRANSFORMERS_CACHE = Join-Path $env:HF_HOME 'transformers'
$env:TORCH_HOME = Join-Path $Models 'torch'
$env:PIP_CACHE_DIR = Join-Path $ProjectRoot '.cache\pip'
$env:HF_HUB_DISABLE_TELEMETRY = '1'
$env:DO_NOT_TRACK = '1'
$env:PIP_DEFAULT_TIMEOUT = '120'
$env:PIP_RETRIES = '8'

if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
    throw 'Python Launcher (py.exe) non trovato. Installa Python 3.11 e riapri PowerShell.'
}
& py -3.11 --version
if ($LASTEXITCODE -ne 0) { throw 'Phis richiede Python 3.11. Installa Python 3.11 e rilancia lo script.' }
if ($RecreateEnvironment -and (Test-Path -LiteralPath $Venv)) {
    $Stamp = Get-Date -Format 'yyyyMMdd-HHmmssfff'
    $RootFull = [IO.Path]::GetFullPath($ProjectRoot)
    $VenvFull = [IO.Path]::GetFullPath($Venv)
    $VenvBackup = [IO.Path]::GetFullPath((Join-Path $ProjectRoot ".venv-backup-$Stamp"))
    if (-not [StringComparer]::OrdinalIgnoreCase.Equals([IO.Path]::GetDirectoryName($VenvFull), $RootFull) -or
        -not [StringComparer]::OrdinalIgnoreCase.Equals([IO.Path]::GetDirectoryName($VenvBackup), $RootFull)) {
        throw 'Percorsi ambiente/back-up non validi: nessun file è stato spostato.'
    }
    Move-Item -LiteralPath $VenvFull -Destination $VenvBackup
    Write-Host "Ambiente precedente conservato in: $VenvBackup"
}
if (-not (Test-Path $Python)) {
    & py -3.11 -m venv $Venv
    if ($LASTEXITCODE -ne 0) { throw 'Creazione .venv non riuscita.' }
}
# Keep the bundled pip version: upgrading it is unnecessary and can block setup
# on a network timeout before any project dependency has been installed.
# CPU-only torch and Whisper avoid loading an optional local CUDA DLL bundle. Ollama
# still uses the GPU independently when it has enough free VRAM.
& $Python -m pip install --disable-pip-version-check --timeout 120 --retries 8 torch --index-url https://download.pytorch.org/whl/cpu
if ($LASTEXITCODE -ne 0) { throw 'Installazione PyTorch CPU non riuscita.' }
& $Python -m pip install --disable-pip-version-check --timeout 120 --retries 8 -r (Join-Path $ProjectRoot 'requirements.txt')
if ($LASTEXITCODE -ne 0) { throw 'Installazione delle dipendenze Phis non riuscita.' }

if ($RepairOnly) {
    $SettingsJson = & $Python (Join-Path $ProjectRoot 'setup_support.py') --print-settings
    if ($LASTEXITCODE -ne 0) { throw 'Lettura configurazione Phis non riuscita.' }
    $Settings = $SettingsJson | ConvertFrom-Json
    $Pythonw = Join-Path $Venv 'Scripts\pythonw.exe'
    & $Python -c 'import tkinter, customtkinter, config, psutil, pyperclip, numpy, sounddevice, torch, faster_whisper, silero_vad, piper_tts'
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $Pythonw)) { throw 'Verifica ambiente Python non riuscita.' }
    $Desktop = [Environment]::GetFolderPath('Desktop')
    $SafeAssistantName = [regex]::Replace($Settings.assistant, '[\\/:*?"<>|]', '-').Trim()
    $ShortcutPath = $null
    if (Test-Path -LiteralPath $ShortcutMarkerPath) {
        $PreviousShortcut = (Get-Content -LiteralPath $ShortcutMarkerPath -Raw).Trim()
        if ($PreviousShortcut -and (Test-Path -LiteralPath $PreviousShortcut)) { $ShortcutPath = $PreviousShortcut }
    }
    if (-not $ShortcutPath) {
        $ShortcutPath = Join-Path $Desktop "$SafeAssistantName.lnk"
        $Index = 2
        while (Test-Path -LiteralPath $ShortcutPath) {
            $ShortcutPath = Join-Path $Desktop "$SafeAssistantName ($Index).lnk"
            $Index++
        }
    }
    $WshShell = New-Object -ComObject WScript.Shell
    $Shortcut = $WshShell.CreateShortcut($ShortcutPath)
    $Shortcut.TargetPath = $Pythonw
    $Shortcut.Arguments = '"' + (Join-Path $ProjectRoot 'launcher_web.py') + '"'
    $Shortcut.WorkingDirectory = $ProjectRoot
    $Shortcut.Description = "Avvia $($Settings.assistant) senza finestra di terminale"
    $Shortcut.IconLocation = (Join-Path $ProjectRoot 'assets\phis_icon.ico')
    $Shortcut.Save()
    [IO.File]::WriteAllText($ShortcutMarkerPath, $ShortcutPath, [Text.UTF8Encoding]::new($false))
    Write-Host "Collegamento aggiornato: $ShortcutPath"
    Write-Host 'Riparazione completata. Modelli, impostazioni, log e file non sono stati modificati.'
    return
}

# -SkipCudaRuntime remains accepted for compatibility; Whisper now always uses CPU.
Write-Host 'Whisper userà CPU int8. Il runtime CUDA locale è disattivato per evitare DLL incomplete; Ollama può usare la GPU.'

function Download-PiperVoice([string]$Voice) {
    $voicePath = Join-Path $PiperDir "$Voice.onnx"
    $configPath = "$voicePath.json"
    if ((Test-Path -LiteralPath $voicePath) -and (Test-Path -LiteralPath $configPath) -and
        (Get-Item -LiteralPath $voicePath).Length -ge 1000000 -and
        (Get-Item -LiteralPath $configPath).Length -ge 1000) {
        Write-Host "Voce Piper già presente: $Voice"
        return $true
    }
    $voiceParts = $Voice.Split('-')
    $name = $voiceParts[1]
    $quality = $voiceParts[2]
    $voiceDir = "it/it_IT/$name/$quality"
    $subpath = "$voiceDir/$Voice"
    $base = 'https://huggingface.co/rhasspy/piper-voices/resolve/main'
    try {
        Invoke-WebRequest -UseBasicParsing -Uri "$base/$subpath.onnx?download=true" -OutFile $voicePath
        Invoke-WebRequest -UseBasicParsing -Uri "$base/$subpath.onnx.json?download=true" -OutFile $configPath
        if ((Get-Item -LiteralPath $voicePath).Length -lt 1000000 -or (Get-Item -LiteralPath $configPath).Length -lt 1000) {
            throw 'Download Piper incompleto.'
        }
        try { Invoke-WebRequest -UseBasicParsing -Uri "$base/$voiceDir/MODEL_CARD?download=true" -OutFile (Join-Path $PiperDir "$Voice.MODEL_CARD") }
        catch { Write-Warning "MODEL_CARD per $Voice non scaricata; consulta la licenza prima dell'uso." }
        return $true
    } catch {
        Remove-Item -LiteralPath $voicePath, $configPath -Force -ErrorAction SilentlyContinue
        Write-Warning "Voce $Voice non scaricabile: $_"
        return $false
    }
}

$Voice = 'it_IT-paola-medium'
if (-not (Download-PiperVoice $Voice)) {
    $Voice = 'it_IT-serena-medium'
    if (-not (Download-PiperVoice $Voice)) { throw 'Download sia di Paola sia di Serena non riuscito.' }
    $ConfigPath = Join-Path $ProjectRoot 'config.py'
    $ConfigText = [IO.File]::ReadAllText($ConfigPath)
    $ConfigText = $ConfigText.Replace('PIPER_VOICE = "it_IT-paola-medium"', "PIPER_VOICE = `"$Voice`"")
    [IO.File]::WriteAllText($ConfigPath, $ConfigText, [Text.UTF8Encoding]::new($false))
}

if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) { throw 'Ollama CLI non trovato; avvia/installalo e ripeti setup.ps1.' }
try { $null = Invoke-RestMethod -Uri 'http://localhost:11434/api/tags' -TimeoutSec 4 }
catch { throw 'Ollama non risponde su localhost:11434. Avvia Ollama e rilancia setup.ps1.' }
function Test-OllamaModel([string]$Name) {
    $TagResponse = Invoke-RestMethod -Uri 'http://localhost:11434/api/tags' -TimeoutSec 5
    $LatestName = if ($Name.Contains(':')) { $Name } else { "${Name}:latest" }
    foreach ($Entry in @($TagResponse.models)) {
        if ($Entry.name -eq $Name -or $Entry.model -eq $Name -or
            $Entry.name -eq $LatestName -or $Entry.model -eq $LatestName) { return $true }
    }
    return $false
}
function Invoke-OllamaPullModel([string]$Name) {
    $Payload = @{ model = $Name; stream = $false } | ConvertTo-Json -Compress
    try {
        $PullResult = Invoke-RestMethod -Uri 'http://localhost:11434/api/pull' -Method Post `
            -ContentType 'application/json' -Body $Payload -TimeoutSec 3600
    } catch {
        $Details = $_.ErrorDetails.Message
        if ([string]::IsNullOrWhiteSpace($Details)) { $Details = $_.Exception.Message }
        throw "Pull Ollama fallito per ${Name}: $Details"
    }
    if ($PullResult.error) { throw "Pull Ollama fallito per ${Name}: $($PullResult.error)" }
    if ($PullResult.status -ne 'success') {
        throw "Risposta inattesa dal pull Ollama per ${Name}: $($PullResult | ConvertTo-Json -Compress)"
    }
}
function Invoke-OllamaCli([string[]]$Arguments) {
    # Native stderr can become a terminating NativeCommandError when the setup
    # script uses ErrorActionPreference=Stop. Capture both streams and preserve
    # the process exit code so a cleanup failure cannot hide the original error.
    $PreviousErrorActionPreference = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        $OutputLines = @(& ollama @Arguments 2>&1 | ForEach-Object { $_.ToString() })
        $ExitCode = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $PreviousErrorActionPreference
    }
    [pscustomobject]@{
        ExitCode = $ExitCode
        Output = ($OutputLines -join [Environment]::NewLine).Trim()
    }
}
function Remove-OllamaModelBestEffort([string]$Name) {
    try {
        $RemoveResult = Invoke-OllamaCli -Arguments @('rm', $Name)
        if ($RemoveResult.ExitCode -ne 0) {
            Add-Content -LiteralPath $TemporaryBasesPath -Value $Name
            $Detail = if ($RemoveResult.Output) { $RemoveResult.Output } else { "exit code $($RemoveResult.ExitCode)" }
            Write-Warning "Rimozione Ollama non riuscita; uninstall.ps1 riproverà ($Name): $Detail"
        }
    } catch {
        try { Add-Content -LiteralPath $TemporaryBasesPath -Value $Name } catch { }
        Write-Warning "Rimozione Ollama non riuscita; uninstall.ps1 riproverà ($Name): $($_.Exception.Message)"
    }
}

$SettingsJson = & $Python (Join-Path $ProjectRoot 'setup_support.py') --print-settings
if ($LASTEXITCODE -ne 0) { throw 'Lettura configurazione Phis non riuscita.' }
$Settings = $SettingsJson | ConvertFrom-Json
$PreviouslyManaged = @()
if (Test-Path -LiteralPath $ManagedModelPath) { $PreviouslyManaged += (Get-Content -LiteralPath $ManagedModelPath -Raw).Trim() }
if (Test-Path -LiteralPath $ManagedModelsPath) { $PreviouslyManaged += Get-Content -LiteralPath $ManagedModelsPath | Where-Object { $_.Trim() } }
$PreviouslyManaged = @($PreviouslyManaged | Where-Object { $_ } | Sort-Object -Unique)
$OwnsExistingModel = $PreviouslyManaged -contains $Settings.model
$TargetModelExists = Test-OllamaModel $Settings.model
$TargetModelExistedBeforeSetup = $TargetModelExists
if ($TargetModelExists -and -not $OwnsExistingModel) {
    throw "Il tag Ollama $($Settings.model) esiste già ma non è segnato come modello Phis. Nessun modello è stato sovrascritto; scegli un altro ASSISTANT_NAME o rimuovi il tag manualmente."
}
$RuntimeModelfile = Join-Path $Models 'Modelfile.runtime'
$Created = $false
$CandidateFailures = @()
if ($TargetModelExists -and $OwnsExistingModel) {
    # A previous setup may have installed Phis successfully and then failed
    # during audio warmup. Keep that model and resume without downloading it again.
    $Created = $true
    $CandidatesToTry = @()
    Write-Host "Modello locale già installato: $($Settings.model); salto la ricreazione."
} else {
    $CandidatesToTry = @($Settings.candidates)
}
foreach ($Candidate in $CandidatesToTry) {
    $HadBase = Test-OllamaModel $Candidate
    $PulledBase = $false
    try {
        if (-not $HadBase) {
            Write-Host "Scarico modello base: $Candidate"
            Invoke-OllamaPullModel $Candidate
            $PulledBase = $true
        }
        $ModelfileContent = @"
FROM $Candidate
PARAMETER num_ctx $($Settings.context)
PARAMETER num_predict $($Settings.tokens)
PARAMETER temperature 0.35
SYSTEM """
$($Settings.system)
"""
"@
        [IO.File]::WriteAllText($RuntimeModelfile, $ModelfileContent, [Text.UTF8Encoding]::new($false))
        Write-Host "Creo modello locale: $($Settings.model)"
        $CreateResult = Invoke-OllamaCli -Arguments @('create', $Settings.model, '-f', $RuntimeModelfile)
        if ($CreateResult.Output) { Write-Host $CreateResult.Output }
        if ($CreateResult.ExitCode -ne 0) {
            $Detail = if ($CreateResult.Output) { $CreateResult.Output } else { "exit code $($CreateResult.ExitCode)" }
            throw "Creazione del modello $($Settings.model) fallita: $Detail"
        }
        if (-not $HadBase) {
            Remove-OllamaModelBestEffort $Candidate
        }
        $Created = $true
        break
    } catch {
        $FailureDetail = $_.Exception.Message
        $CandidateFailures += "$Candidate -> $FailureDetail"
        Write-Warning "Modello $Candidate non riuscito: $FailureDetail"
        if ($PulledBase) {
            Remove-OllamaModelBestEffort $Candidate
        }
        if (-not $TargetModelExistedBeforeSetup) {
            try {
                if (Test-OllamaModel $Settings.model) { Remove-OllamaModelBestEffort $Settings.model }
            } catch {
                Write-Warning "Verifica del modello Phis parziale non riuscita; controlla Ollama: $($_.Exception.Message)"
            }
        }
    }
}
Remove-Item -LiteralPath $RuntimeModelfile -Force -ErrorAction SilentlyContinue
if (-not $Created) {
    throw "Nessun modello base ha funzionato. Dettagli:`n$($CandidateFailures -join [Environment]::NewLine)"
}

$RemainingManaged = @()
foreach ($OldModel in $PreviouslyManaged) {
    if ($OldModel -eq $Settings.model) { continue }
    if (Test-OllamaModel $OldModel) {
        $RemoveResult = Invoke-OllamaCli -Arguments @('rm', $OldModel)
        if ($RemoveResult.Output) { Write-Host $RemoveResult.Output }
        if ($RemoveResult.ExitCode -ne 0) { $RemainingManaged += $OldModel }
    }
}
[IO.File]::WriteAllText($ManagedModelPath, $Settings.model, [Text.UTF8Encoding]::new($false))
if ($RemainingManaged.Count -gt 0) {
    [IO.File]::WriteAllText($ManagedModelsPath, ($RemainingManaged -join [Environment]::NewLine), [Text.UTF8Encoding]::new($false))
} else {
    Remove-Item -LiteralPath $ManagedModelsPath -Force -ErrorAction SilentlyContinue
}

if (-not $SkipModelWarmup) {
    Write-Host 'Scarico i modelli Whisper base e Silero VAD nella cartella locale...'
    & $Python (Join-Path $ProjectRoot 'setup_support.py') --warmup
    if ($LASTEXITCODE -ne 0) { throw 'Download/preparazione modelli audio non riuscito.' }
}

Write-Host ''
Write-Host "Installazione completata in: $ProjectRoot"
Write-Host "Modello Ollama: $($Settings.model)"
Write-Host "Voce Piper: $Voice"
$Desktop = [Environment]::GetFolderPath('Desktop')
$SafeAssistantName = [regex]::Replace($Settings.assistant, '[\\/:*?"<>|]', '-').Trim()
$ShortcutPath = $null
if (Test-Path -LiteralPath $ShortcutMarkerPath) {
    $PreviousShortcut = (Get-Content -LiteralPath $ShortcutMarkerPath -Raw).Trim()
    if ($PreviousShortcut -and (Test-Path -LiteralPath $PreviousShortcut)) { $ShortcutPath = $PreviousShortcut }
}
if (-not $ShortcutPath) {
    $ShortcutPath = Join-Path $Desktop "$SafeAssistantName.lnk"
    $Index = 2
    while (Test-Path -LiteralPath $ShortcutPath) {
        $ShortcutPath = Join-Path $Desktop "$SafeAssistantName ($Index).lnk"
        $Index++
    }
}
try {
    $Pythonw = Join-Path $Venv 'Scripts\pythonw.exe'
    & $Python -c 'import tkinter, customtkinter'
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $Pythonw)) { throw 'Python Tk non disponibile.' }
    $WshShell = New-Object -ComObject WScript.Shell
    $Shortcut = $WshShell.CreateShortcut($ShortcutPath)
    $Shortcut.TargetPath = $Pythonw
    $Shortcut.Arguments = '"' + (Join-Path $ProjectRoot 'launcher_web.py') + '"'
    $Shortcut.WorkingDirectory = $ProjectRoot
    $Shortcut.Description = "Avvia $($Settings.assistant) senza finestra di terminale"
    $Shortcut.IconLocation = (Join-Path $ProjectRoot 'assets\phis_icon.ico')
    $Shortcut.Save()
    [IO.File]::WriteAllText($ShortcutMarkerPath, $ShortcutPath, [Text.UTF8Encoding]::new($false))
    Write-Host "Collegamento creato sul Desktop: $ShortcutPath"
} catch {
    Write-Warning "Collegamento Desktop non creato: $_. Puoi avviare la finestra con start.ps1."
}
# Registra l'account Windows corrente come owner autorizzato. Se il campo
# e' gia' impostato non viene toccato; se resta vuoto il controllo e'
# disattivato e qualsiasi account locale puo' usare Phis.
$SettingsFile = Join-Path $ProjectRoot 'settings.json'
try {
    if (Test-Path -LiteralPath $SettingsFile) {
        $OwnerSettings = Get-Content -LiteralPath $SettingsFile -Raw -Encoding UTF8 | ConvertFrom-Json
    } else {
        $OwnerSettings = [pscustomobject]@{}
    }
    if (-not $OwnerSettings.owner_windows_user) {
        $OwnerSettings | Add-Member -NotePropertyName owner_windows_user -NotePropertyValue $env:USERNAME -Force
        # Senza BOM: config.py legge il file come UTF-8 semplice.
        [IO.File]::WriteAllText($SettingsFile, ($OwnerSettings | ConvertTo-Json -Depth 8), [Text.UTF8Encoding]::new($false))
        Write-Host "Account owner registrato in settings.json: $env:USERNAME"
    }
} catch { Write-Warning "Impossibile registrare owner_windows_user in settings.json: $_" }
Write-Host 'Avvio rapido: fai doppio clic sul collegamento sul Desktop.'

