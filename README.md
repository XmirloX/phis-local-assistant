# Phis

Assistente vocale e chat in italiano per Windows, con modelli eseguiti in locale tramite [Ollama](https://ollama.com).

> **Progetto sperimentale.** Phis può aprire programmi, scrivere file e digitare sul tuo PC. Leggi [Sicurezza](#sicurezza) prima di usarlo.

## Come è stato sviluppato

Phis è un mio progetto. Le decisioni, le soluzioni e le funzionalità sono state ideate da me. Per la realizzazione ho gestito diversi agenti AI di programmazione, dividendo i compiti tra loro.

## Cosa fa

- Conversazione a voce (wake word «Phis») o in chat, con risposte vocali in streaming.
- Apre app e siti, esegue un catalogo di azioni per browser, Spotify, VS Code, Discord, Teams e Impostazioni di Windows.
- Legge appunti e file di testo nelle cartelle consentite; scrive file TXT e CSV dopo conferma.
- Legge lo schermo su richiesta (OCR oppure un modello vision), con anteprima prima dell'invio.
- Memoria locale consultabile e cancellabile.
- Finestra principale, barra compatta Mini-Phis (`Ctrl+Shift+Spazio`) e controllo di RAM e VRAM.

## Requisiti

- Windows 10 o 11
- Python 3.11 con Python Launcher (`py`)
- Ollama installato e avviato
- Il progetto è pensato per una GPU con 4 GB di VRAM; serve VRAM libera per caricare il modello
- Connessione Internet durante l'installazione

## Installazione

1. Scarica o clona il repository ed entra nella cartella.
2. Controlla che Ollama sia avviato.
3. Da PowerShell:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\setup.ps1
```

4. Apri il collegamento creato sul Desktop e premi **Avvia ascolto**.

`setup.ps1` crea l'ambiente `.venv`, installa le dipendenze, scarica Whisper, Silero VAD e la voce Piper `it_IT-paola-medium` e crea in Ollama il modello `phis-uncensored`.

`setup.ps1` registra il tuo utente Windows in `settings.json` (`owner_windows_user`): se Phis viene avviato da un altro account, blocca la sessione. Lasciando il campo vuoto il controllo è disattivato.

`.\start.ps1` avvia solo il motore vocale, senza interfaccia grafica.

### Componente facoltativo

```powershell
ollama pull moondream   # lettura dello schermo con Vision
```

## Modello usato

Il modello predefinito deriva da `feadxus/Llama-3.2-3B-Instruct-abliterated`, una variante di Llama 3.2 pubblicata da terzi in cui i rifiuti del modello originale sono stati rimossi. Può produrre contenuti che il modello originale non produrrebbe. Puoi scegliere un altro modello installato in Ollama dalle **Impostazioni**.

## Privacy

- Le richieste al modello vanno all'istanza Ollama sul tuo PC.
- Le ricerche e i siti aperti passano dal browser e dal motore di ricerca.
- `data/` contiene memoria e cronologia degli scambi; `logs/` può contenere richieste e risposte. Sono esclusi da Git: non condividerli senza controllarli.

## Sicurezza

- Scrittura di file, digitazione e chiusura di processi richiedono conferma, così come gli indirizzi web proposti dal modello. Le azioni distruttive sono disattivate.
- Lettura di file e appunti e apertura di app avvengono **senza conferma**, come i siti che chiedi di aprire con un comando diretto. Un testo malevolo letto da Phis (file, appunti, schermo) potrebbe influenzare le risposte del modello.
- La conferma vocale non riconosce chi parla: chiunque sia udibile dal microfono può confermare.
- Non eseguire Phis come amministratore.

Dettagli in [SECURITY_POLICY.md](SECURITY_POLICY.md).

## Test

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

## Disinstallazione

Esegui `.\uninstall.ps1`, poi elimina la cartella.

## Licenza

[GPL-3.0](LICENSE). Le voci Piper e i modelli scaricati durante l'installazione hanno licenze proprie.
