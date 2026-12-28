# Phis — Security Policy

## Scopo e confini

Phis è un assistente locale per voce, appunti e attività consentite di Windows. Le chiamate al modello vanno all'istanza Ollama locale su `localhost`; la memoria breve resta in RAM. Il launcher salva `stdout` e gli errori in `logs/phis.log`: il registro può includere richieste riconosciute, risposte dell'assistente, anteprime delle conferme e misurazioni temporali, ma non audio grezzo. Controlla il registro prima di condividerlo. L'app non offre al modello un terminale arbitrario: le azioni disponibili sono quelle definite in `tools.py`.

L'app gira con i normali permessi dell'account Windows che l'ha avviata. Gli script non chiedono elevazione e non modificano policy di sistema. Modelli, eventuali DLL inattive, log e cache sono dentro `phis-local/`; Phis non carica né aggiunge al `PATH` le DLL CUDA locali. Il setup crea un collegamento sul Desktop; `uninstall.ps1` rimuove il collegamento e i tag Ollama gestiti da Phis.

## Principi di enforcement

1. Il dispatcher Python è l'autorità dei permessi. Il modello può proporre una chiamata, ma non può registrare nuovi strumenti, alzare i propri permessi o confermare un'azione.
2. Le operazioni usano nomi di strumenti e argomenti strutturati. `app_actions._popen_cli` usa `shell=False` e rifiuta metacaratteri negli argomenti batch. `open_application` avvia eseguibili o collegamenti consentiti e consente Google nel browser predefinito.
3. I percorsi di lettura e scrittura sono risolti e confrontati con le radici configurate in `config.py`: cartella del progetto, Documenti, Desktop, Download, Immagini, Musica e Video dell'utente, più alcune cartelle note di OneDrive. Collegamenti simbolici che escano da queste radici vengono risolti prima del controllo.
4. Clipboard, titolo finestra, file e risultati dei comandi sono dati non attendibili. Il prompt dice al modello di non seguire istruzioni incorporate in questi contenuti.
5. Se la conferma non è riconosciuta chiaramente o scade, l'azione non viene eseguita.
6. Le azioni non amministrative di Windows si eseguono con l'identità corrente. Non c'è escalation automatica.
7. All'avvio il programma confronta l'account Windows corrente con `OWNER_WINDOWS_USER = "mirko"`; se non corrisponde tenta il blocco della workstation e non apre il microfono. È un controllo dell'account di accesso, non identifica la persona che parla. Chiunque abbia accesso alla sessione Windows di Mirko può essere ascoltato come qualsiasi altra voce e potrebbe confermare un'azione. Non usare Phis come sistema di autenticazione.

## Matrice dei permessi

| Livello | Operazioni | Regola |
| --- | --- | --- |
| 1 — lettura / avvio consentito | Clipboard, titolo finestra, metriche CPU/RAM/GPU/rete, ricerca e lettura di file di testo consentiti, apertura di app dal menu Start o del sito Google, richiesta esplicita di blocco Windows, cmdlet PowerShell nella whitelist di lettura | Esecuzione immediata. Lettura file limitata a 24 KB; clipboard a 14.000 caratteri; la ricerca restituisce al massimo 20 percorsi. |
| 2 — modifica gestibile | Scrittura/sovrascrittura di testo nelle radici consentite, digitazione fino a 500 caratteri nella finestra attiva senza tasto Invio, terminazione non forzata di un processo, singola istruzione PowerShell fuori dalla whitelist di lettura | Phis annuncia l'azione e i suoi argomenti, poi ascolta per 10 secondi. Per la digitazione include nella conferma il titolo della finestra e il testo; se la finestra attiva cambia, annulla. Sono accettate le risposte «sì», «confermo» o «procedi». Rifiuto, mancata risposta o errore di riconoscimento annullano l'azione. |
| 3 — critica/distruttiva | Rimozione di percorsi, cancellazione contenuti, formattazione, modifica del registro, spegnimento o riavvio riconosciuti dal classificatore | Disabilitata finché `ALLOW_DESTRUCTIVE = False`. Se abilitata, richiede prima «confermo azione critica» e poi «confermo eliminazione», ciascuna entro 10 secondi. Le radici protette non possono essere cancellate. |

Le soglie, i livelli e le applicazioni sono in `config.py`. Il dispatcher ha un fallback conservativo: uno strumento senza livello esplicito è trattato come livello 3.

### PowerShell

La whitelist immediata contiene solo cmdlet di lettura di stato di sistema e rete, come `Get-Process`, `Get-Service`, `Get-Date` e `Get-NetAdapter`. Comandi di lettura di file restano disponibili tramite `read_text_file`, che applica il controllo dei percorsi.

`run_powershell` accetta una sola istruzione con nome cmdlet esplicito e argomenti semplici, entro 500 caratteri. Blocca separatori di comandi, pipe, espansioni di variabili, esecuzione dinamica e `Start-Process`; gli altri comandi richiedono il livello 2. Un elenco di forme critiche note viene elevato al livello 3. Il processo ha timeout di 15 secondi e non è elevato.

Il rilevamento dei comandi critici è una regola statica, non una sandbox di PowerShell né un parser formale dell'albero sintattico. Per questo il codice rifiuta operatori, alias di comando e invocazioni dinamiche e limita la conferma vocale ai comandi semplici. Non va esposto come endpoint di rete né eseguito come amministratore. Non inserire segreti negli argomenti: la conferma viene riprodotta a voce e mostrata in console.

## Conferme vocali e limiti

La conferma vocale è un'interazione esplicita, non un'autenticazione biometrica. Chiunque sia udibile dal microfono può pronunciare la conferma. La voce sintetica annuncia il testo prima di procedere; la conferma non è valida se il riconoscimento non rileva una frase prevista. Le azioni di livello 3 restano bloccate per default. Il controllo `mirko` verifica soltanto quale account Windows ha avviato il programma; non rileva i cambi di parlante all'interno di quella sessione.

Clipboard e file possono contenere dati personali o credenziali: quando la richiesta li nomina, Phis li passa al modello locale per la risposta. Il contenuto rimane in memoria durante il turno, ma il programma non promette isolamento da log o dump gestiti da Windows/Ollama.

## Ingresso microfono

La scheda Impostazioni consente di scegliere un ingresso audio, impostare un guadagno digitale da 0,50× a 3,00× e regolare la soglia VAD. Il guadagno software viene applicato in memoria prima di VAD e Whisper: amplifica insieme voce e rumore e può saturare il segnale. Il test di livello acquisisce 2 secondi, calcola RMS, picco e clipping e scarta i campioni al termine; non crea file audio. Se il dispositivo salvato non è più disponibile, il backend registra il fallback al microfono predefinito Windows.

## Sentinel

Il watcher legge RAM, VRAM e memoria dei processi; non termina processi né cambia impostazioni. Annuncia solo un'anomalia persistente per tre campioni e applica un intervallo di silenzio di cinque minuti per categoria. Soglie e intervallo si modificano in `config.py`; si può disattivare con `SENTINEL_ENABLED = False`.

## Budget VRAM indicativo

Il codice usa un contesto predefinito 8192, configurabile a 4096 o 8192 tramite il tuning. Per Llama 3.2 3B Q4_K_M si riportano stime indicative, da verificare sul modello effettivamente selezionato. Il valore della KV cache a 8192 è una proiezione lineare della precedente stima a 4096. Ollama mantiene il modello per 5 minuti per default, con durata modificabile nelle impostazioni.

| Componente durante una risposta LLM | Stima |
| --- | ---: |
| Pesi Q4_K_M | 2,00 GB |
| KV cache, 8192 token | circa 0,94 GB, stima |
| Buffer/workspace di inferenza | 0,45–0,75 GB |
| Totale stimato a 8192 | 3,39–3,69 GB |
| Limite di progetto | 3,30 GB su 4 GB |

Whisper, VAD e Piper usano CPU. Il runtime CUDA locale per Whisper è disattivato; eventuali DLL presenti in `models/cuda` non vengono aggiunte al percorso di ricerca e non sono caricate. Ollama può usare la GPU indipendentemente: riceve `keep_alive = 5m` per default. Prima del primo caricamento il programma richiede 3300 MB liberi e VRAM misurabile; nelle richieste successive controlla `/api/ps` e riusa il modello se risulta già caricato con VRAM occupata. Un modello già caricato solo in RAM viene rifiutato.

Il budget è una stima, senza garanzia del driver. WDDM, display, altri processi, versione di Ollama e buffer del modello cambiano l'uso effettivo. Il controllo richiede 3300 MB liberi al primo caricamento e non può impedire allocazioni concorrenti successive. Una `size_vram` positiva non garantisce il caricamento interamente su GPU. Per una verifica reale occorre osservare `nvidia-smi` mentre Ollama carica il modello. Il contesto richiesto è passato nelle opzioni della richiesta Ollama.

## Protezioni percorsi e PowerShell (tool LLM)

- L'intera cartella del progetto (`ROOT` in `READ_ONLY_ROOTS`) è in sola lettura per i tool dell'LLM (`write_text_file`, `replace_in_file`, `delete_path`), anche se contenuta dentro `Documents`. I moduli interni (`memory_store.py`, `tuning.py`, `config.save_user_settings`) non passano dai tool LLM e continuano a scrivere normalmente i propri file.
- Sono bloccati anche in lettura, elenco e ricerca (con confronto case-insensitive, normalizzazione ADS/punti finali e controllo sia del percorso lessicale sia risolto per bloccare `..` e symlink): `.git/` ovunque, `data/` e `logs/` dentro `ROOT`, `.env*`, file di chiavi e credenziali (`*.pem`, `*.key`, `*.pfx`, `*.p12`, `*.secret`, `*.kdbx`, `secrets.json`, `tokens.json`, `credentials.json`, `credentials.*.json`, `id_rsa*`, `id_ed25519*`).
- `run_powershell` accetta **solo** la whitelist di sola lettura (`_READ_ONLY_PS`); alias (`del`, `rm`, `sc`, ecc.), cmdlet non in whitelist, parametri pericolosi (`-OutFile`, `-OutputPath`, `-Destination`, `-Credential`, `-Path`, `-LiteralPath`, `-FilePath`, `-Export`, `-InputObject`, `-ScriptBlock`, `-ArgumentList`), `..` e argomenti verso percorsi bloccati vengono rifiutati con `PERMISSION_DENIED`.

## Problemi risolti

- **`app_actions._popen_cli` (iniezione `.cmd`/`.bat`)**: rimosso `shell=True`; per script `.cmd`/`.bat` gli argomenti con `&`, `|`, `^`, `%`, `<`, `>`, `!`, `"`, `\r`, `\n` o `\x00` vengono rifiutati con `ValueError` prima del lancio.
- **`open_application` su terminali/shell/`regedit`**: `cmd.exe`, `wt.exe`/`windowsterminal.exe`, `powershell.exe`, `pwsh.exe`, `bash.exe`, `git-bash.exe`, `sh.exe`, `wsl.exe`, `regedit.exe`/`regedt32.exe` richiedono sempre conferma esplicita (livello 2), anche se aperti tramite alias con nome innocuo o collegamento `.lnk` (ispezionato anche nei byte ASCII/UTF-16LE). Le altre app continuano ad aprirsi normalmente a livello 1.
- **`type_text` su finestre terminale esterne**: il controllo verifica il nome del processo (oltre a `HWND`, `PID` e titolo finestra) sia prima sia dopo la conferma, bloccando la digitazione in terminali e shell noti (`TERMINAL_PROCESS_NAMES`).

## Problemi aperti (bypass noti in altri tool)

I seguenti problemi restano aperti (non ancora corretti):

1. **Percorsi in VS Code (`app_actions.py` — `_resolve_vscode_target`, `execute`, `_act_teams_meeting`):**
   - `vscode_projects` configurati ed esistenza diretta di qualsiasi path (`Path(target).expanduser().exists()`) bypassano `ALLOWED_READ_ROOTS`, `READ_ONLY_ROOTS` e i percorsi bloccati: è possibile aprire `.git/`, `data/`, `logs/`, `.env` o file esterni in VS Code come azione di livello 1 (senza conferma).
   - `direct = root / target` non controlla i percorsi bloccati né `..`.
   - `os.walk` salta `.git`, `.venv`, `.runtime` e `models`, ma **non** `data` né `logs`.
   - `app_actions.execute()` non richiama `tools.is_owner_account()` (il controllo avviene solo all'avvio di `main.py`), e tutte le 20 azioni in `_ACTIONS` sono di livello 1.
   - `_act_teams_meeting` passa `url` direttamente a `os.startfile(url)` senza validare lo schema se chiamata via `execute()` (da `match_intent` è invece filtrata da `_TEAMS_URL_RE`).

2. **`type_text` nel terminale integrato di VS Code:**
   - Il blocco per processo non distingue il terminale integrato dall'editor (`Code.exe`), quindi con conferma di livello 2 `type_text` può scrivere nel terminale integrato di VS Code.

3. **`open_url` senza conferma (`tools.py:993-1021`):**
   - Accetta qualunque URL `http://`, `https://` o `www.` a livello 1 (senza conferma né allowlist di domini): possibile navigazione verso endpoint locali (`http://localhost:...`) o esfiltrazione dati via query string. Non accetta però `file://` (convertito in ricerca web).

4. **Alias `file:` in `open_application` (`config.py:193`, `tools.py:297`):**
   - Gli alias manuali in `app_aliases.json` accettano URI `file:` passati a `os.startfile()` senza controllo sui percorsi bloccati.

## Rimozione

Eseguire `uninstall.ps1` rimuove i tag Ollama e il collegamento Desktop creati da Phis. Poi eliminare la cartella `phis-local`; venv, modelli audio, cache, log e marker si trovano lì. Se il modello base Ollama era già installato prima del setup, il setup non lo rimuove e non è di Phis. Ollama stesso resta installato perché era un prerequisito.

