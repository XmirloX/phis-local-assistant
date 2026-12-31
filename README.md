# Phis Local

Assistente vocale e chat locale per Windows. Il nome si modifica cambiando solo `ASSISTANT_NAME` in `config.py`: wake word, tag Ollama e system prompt sono derivati da quella variabile.

## Conversazione e controlli

Durante un turno il pulsante **Stop risposta** interrompe la generazione e
l'audio del turno; **Ferma ascolto** continua a fermare il processo. Lo stop
non annulla azioni già eseguite. Le azioni che richiedono conferma mostrano
l'anteprima e i pulsanti **Conferma** e **Annulla** anche in Mini-Phis. Le
conferme vocali e scritte restano disponibili. Le azioni critiche mantengono
le due conferme previste dalla policy.

In chat, Invio invia e Maiusc+Invio aggiunge una riga. **Nuova chat** azzera
lo storico del modello e interrompe il turno in corso. Il testo in risposta
può essere copiato dai pulsanti della chat, inclusi i blocchi di codice.
Il rendering accetta una sintassi Markdown limitata e tratta l'HTML come
testo. In Informazioni, **Verifica Ollama** aggiorna lo stato della
connessione locale. Le impostazioni non salvate sono segnalate; la riduzione
del movimento ha un'anteprima immediata.

Mini-Phis usa una barra da 56 px e una larghezza minima di 440 px.
Le vecchie geometrie della barra chiusa vengono normalizzate all'avvio.
La dimensione della card aperta viene ricordata separatamente. Trascina
l'impugnatura a sinistra per spostare la barra e quella sotto la card per
ridimensionarla. Il pulsante blu diventa Stop durante un turno. Esc nasconde
la barra, la freccia su richiama l'ultimo messaggio scritto e l'avatar apre
la finestra principale.

Il piano per latenza, comprensione vocale, qualità delle risposte, azioni e
tuning è in `STATO.md`, nella sezione «Obiettivi attuali e piano proposto».
Le attività pianificate sono indicate in `STATO.md`. La prima modifica alla
cattura vocale usa una soglia di mantenimento VAD e conserva una breve coda
per Whisper. Il beneficio sul microfono reale deve ancora essere misurato.
Per riepilogare i tempi registrati esegui `.\\.venv\\Scripts\\python.exe analyze_metrics.py`.
Il report include mediana, P95 e massimo.
Il tuning confronta i nuovi esperimenti con turni comparabili per ingresso,
percorso, schermo e tipo di latenza. Può attendere più a lungo se tali turni
sono rari.
In caso di errore di inizializzazione audio, il worker segnala il problema e
rilascia l’attesa del turno. Un worker che non si arresta impedisce un nuovo
stream fino alla sua terminazione.
Le chiamate agli strumenti con argomenti JSON non validi vengono rifiutate
prima dell’esecuzione.
La suite golden rifiuta anche le chiamate agli strumenti presentate come risposte
testuali. Il confronto con parole attese richiede ancora una valutazione umana per la correttezza dei contenuti.

L'interfaccia desktop è `launcher_web.py` (pywebview/WebView2, tema scuro): chat, registro tecnico, impostazioni, Mini-Phis e icona nella system tray. `launcher.py` (CustomTkinter) resta come fallback.

## Installazione

Requisiti: Windows 10/11, Python 3.11 con Python Launcher, Ollama già installato e avviato. Da PowerShell, nella cartella `phis-local`:

    Set-ExecutionPolicy -Scope Process Bypass
    .\setup.ps1
    .\start.ps1

Lo script crea `.venv`, installa PyTorch CPU e le dipendenze, scarica in `models/` i modelli audio (Whisper, Silero VAD, Piper `it_IT-paola-medium`) e crea in Ollama un modello derivato `phis-uncensored` da Llama 3.2 3B Q4_K_M. Whisper usa CPU int8: il runtime CUDA locale è disattivato perché DLL incomplete possono impedire l'avvio di Python. Ollama può continuare a usare la GPU. Se il primo modello Ollama non è disponibile prova Anything-2 4B Lite. La VAD e Piper sono CPU. Il modello conversazionale effettivo è selezionabile in **Impostazioni** (attualmente `llama3.2:latest` in `settings.json`).

Per le scelte imposte dai **4 GB di VRAM** (Vision mai residente, niente fine-tuning/RAG/TTS neurale pesante) vedi `limiti_hardware_e_scelte_phis.md`.

Prima dell'installazione, `setup.ps1 -SkipModelWarmup` evita il download iniziale dei modelli Whisper e Silero; saranno scaricati al primo uso. È richiesto accesso Internet durante il setup per i pacchetti e i modelli. Le richieste conversazionali restano sull'istanza Ollama locale.

Se PyPI o l'indice PyTorch va in timeout, interrompi lo script, verifica la connessione e rilancia `.\setup.ps1`: pip usa retry e timeout estesi e conserva la cache locale in `.cache/pip`.

## Avvio rapido senza terminale

Al termine del setup trovi un collegamento sul Desktop con il nome dell'assistente. Aprilo con un doppio clic e premi **Avvia ascolto**. La finestra mostra conversazione, registro tecnico e impostazioni. Il pallino verde indica che il flusso microfono è aperto; il blu indica che il sensore VAD ha rilevato voce e Whisper la sta trascrivendo. Quando Phis parla o attende una conferma, il riquadro di stato lo segnala; il microfono viene messo in pausa durante l'audio di Phis. Non serve lasciare aperto un terminale. `start.ps1` resta disponibile come avvio manuale.

**Mini-Phis**: la sidebar (o la scorciatoia globale configurabile in Impostazioni, default `Ctrl+Shift+Spazio`) apre una barra compatta scura in primo piano per chat rapida senza spostare le finestre; `Esc`/`×` la nasconde e la geometria viene ricordata. **System tray**: chiudendo la finestra Phis resta attivo in background con il Mini-Phis (opzione "Chiudi nella barra di sistema", disattivabile); dal menu tray si può riaprire tutto o uscire definitivamente.

## Uso

Pronuncia «Phis» (se Whisper non la riconosce, prova «Fìs»). Dopo una richiesta Phis resta in sessione per 5 minuti, così puoi dare i comandi successivi senza ripetere il nome. Nella scheda **Impostazioni** scegli il dispositivo di ingresso, regola il guadagno digitale, la sensibilità VAD e la pausa prima della trascrizione; il test di 2 secondi mostra RMS, picco e clipping e conserva il campione solo in memoria. Il guadagno software amplifica anche i rumori: se il test segnala clipping, riducilo. Velocità, durata della sessione e permanenza del modello Ollama in memoria si configurano nella stessa scheda. La modalità rapida usa Whisper beam 1 e risposte fino a 192 token; quella più precisa aumenta il lavoro di riconoscimento e il limite di risposta a 384 token. Le risposte conversazionali arrivano in streaming e Piper inizia a pronunciarle frase per frase su un worker separato; i numeri e le abbreviazioni comuni restano uniti. Le richieste agli strumenti non vengono inviate a Piper e usano ancora le conferme esistenti. **Ferma** annulla lo stream e interrompe la riproduzione corrente; il microfono resta in pausa fino allo svuotamento della coda audio. Con il keep-alive attivo, Phis precarica Ollama in background all'avvio per accorciare l'attesa della prima richiesta; il modello può occupare la VRAM fino allo scadere del tempo scelto. Se Ollama non è avviato, Phis segnala subito che il server locale non è raggiungibile: avvia Ollama dal menu Start e riprova.

**Modalità chat**: puoi scrivere nella chat (o passare alla chat senza microfono) e Phis risponde come con la voce; le conferme degli strumenti si danno a video.

**Contesto schermo**: premi l’occhio per scegliere una finestra e il metodo. Scrivi prima la domanda in chat, poi premi **Cattura anteprima**. Puoi controllare l’immagine e il testo che riceverà Phis prima di premere **Allega alla chat**. Da Mini-Phis si apre la selezione nella finestra principale. In automatico le richieste esplicite di trascrizione usano il testo selezionato o l’OCR; le altre usano prima Vision. Se Vision fallisce, l’eventuale passaggio a OCR viene segnalato. Le modalità esplicite non cambiano motore automaticamente. Vision usa il modello Ollama locale configurato, con `keep_alive: 0`; deve essere già installato. Il modello di chat riceve la descrizione testuale, che può essere incompleta o inesatta. Le immagini restano in memoria durante l’operazione.

Phis può aprire collegamenti per le app presenti nel menu Start, aprire siti/ricerche web nel browser (riusando le schede già aperte invece di duplicarle), leggere e modificare file di testo nelle cartelle personali consentite ed elencare le finestre aperte. Prima di scrivere un file o digitare, legge un'anteprima e aspetta la conferma; la digitazione automatica non preme Invio. Le azioni non disponibili o non sicure vengono rifiutate invece di essere simulate. Le eliminazioni restano disattivate. Gli errori degli strumenti vengono memorizzati in `.runtime/lessons.json` e iniettati come regole nel prompt per non ripeterli.

## Memoria utente

`memory_store.py` tiene una memoria persistente e locale in `data/` (mai fuori dalla cartella Phis, nessuna chiamata di rete):

- `profile.json` — fatti stabili con `id`, `testo`, `categoria` (preferenza, abitudine, app, persona, correzione, vocabolario), `fonte`, `data`, `confidenza`, `stato` (confermato/provvisorio).
- `events.jsonl` — log append-only degli scambi (input, risposta, esito), scritto in modo asincrono fuori dal percorso critico: nessun effetto misurabile su `PHIS_METRIC`.
- `memory_changes.jsonl` — storico di ogni modifica: ogni cancellazione è reversibile.
- `pending_facts.json` — candidati importanti/ambigui in attesa di conferma vocale; `learning_frozen` è il marcatore di congelamento.

**Comandi** (voce o chat): «cosa sai di me», «cosa hai imparato oggi», «ricorda che …», «dimentica X», «dimentica tutto su Y», «dimentica tutto», «conferma memoria», «annulla memoria», «congela l'apprendimento» / «riattiva l'apprendimento». Il pannello **Memoria** nella sidebar mostra elenco, data, fonte e pulsante elimina.

**Consolidamento**: dopo ~3 minuti di inattività un thread chiama Ollama sull'ultimo log e validata l'uscita contro uno schema JSON; se non è valida viene scartata senza errori. Fatti a basso rischio entrano come `provvisorio`; importanti o ambigui vengono chiesti a voce («Ho imparato che … Lo tengo?») e diventano `confermato` solo con un sì. Il riassunto del profilo (max ~300 token, confermati prima) va in coda al messaggio utente come `<memory_context>`: è DATO, non istruzione — non tocca permessi né il sistema a 3 livelli. Testo da schermo/OCR/appunti non genera mai fatti senza conferma esplicita. Password, token e numeri di carta vengono filtrati prima di ogni scrittura.

Test: `python -m unittest tests.test_memory_store` (schema, cancellazione+storico, congela, injection, filtri sensibili).

## Tuning controllato

`tuning.py` + `tuning_limits.json` + `tuning.json` regolano i parametri di Phis misurando l'effetto reale, con rollback automatico. I limiti (min/max/step) sono fissi in `tuning_limits.json`: il sistema non può mai modificarli, né il codice, né i permessi.

**Parametri**: `vad_threshold` (0.20–0.75 step 0.05), `input_gain` (0.50–3.00 step 0.10), `followup_seconds` (60/300/600), `ollama_num_ctx` (4096/8192), `whisper_prompt` (default/v2/profile — «profile» aggiunge il lessico personale dai fatti confermati della memoria), `ollama_model` (modelli 3B installati, verificati via `/api/tags`), `whisper_model` (base/small, **richiede riavvio**: la misura parte al prossimo avvio).

**Come funziona**: un watcher a sessione inattiva (~90 s senza turni) lancia `tuning.tick()`, che legge `data/events.jsonl` (lo stesso logger della memoria — niente secondo log) ed estrae `metrics` (latenze per fase: VAD, ASR, LLM ttft/totale, primo audio, turno) e `signals` (ripetizione della frase entro 20 s, «non ho detto/sbagliato», correzione ASR). Un esperimento alla volta: UN parametro, almeno 30 interazioni (configurabile in `tuning.json`), confronto con la baseline recente. Si accetta solo se la latenza migliora ≥2% **e** il tasso di errori impliciti non peggiora oltre +5%. Le modifiche a modello/num_ctx/prompt eseguono prima la golden suite (`tests/golden/`, 52 richieste): se fallisce, rollback. `whisper_model` va in `pending_restart` e si misura dopo il riavvio. Ogni prova ed esito va in `tuning_history.jsonl` con `PHIS_TUNING` nel log.

**Comandi**: «stato del tuning», «annulla ultima ottimizzazione» (ripristina il valore precedente dell'ultimo accept), «congela il tuning» / «riattiva il tuning». Pannello **Memoria → Tuning** con valori correnti, limiti e storico.

**Serializzazione**: il tuner non parte mai durante un turno, durante il consolidamento memoria o durante la golden suite (stessa VRAM/Ollama). La raccolta è solo in idle: nessun overhead sulla risposta.

**Rollback manuale**: «annulla ultima ottimizzazione» in chat, il pulsante «Annulla ultima» nel pannello, oppure modificando a mano `settings.json`/`tuning_history.jsonl`.

Test: `python -m unittest tests.test_tuning` (rollback su errori, freeze, limiti, golden).

## Misurazioni dei turni

Per confrontare voce, chat, risposte dirette e richieste al modello, usa anche
`.\.venv\Scripts\python.exe .\analyze_metrics.py --events .\data\events.jsonl`.
Le versioni precedenti del registro eventi possono apparire nel gruppo `unknown`.

Il log registra una riga `PHIS_TURN_METRIC` per ogni richiesta riconosciuta. La riga contiene solo tempi e stato, senza trascrizione o testo della richiesta. Include fine del parlato, attesa VAD, ASR, preparazione con controllo GPU, primo output e fine generazione Ollama, primo audio Piper e fine turno. Il dato principale è `speech_end_to_first_audio_s`, cioè il tempo dalla fine rilevata del parlato al primo avvio della riproduzione di Phis; la fine del parlato è stimata dall'ultimo frame VAD positivo. Il launcher e `main.py` forzano UTF-8 sull'output Python e decodificano il log in modo incrementale; se `phis.log` contiene byte legacy non UTF-8, lo conserva rinominandolo `phis-legacy-*.log` e crea un log UTF-8 nuovo. Il corpo JSON inviato a Ollama viene codificato in UTF-8. Per calcolare mediana e valore peggiore delle fasi:

    .\.venv\Scripts\python.exe .\analyze_metrics.py

Senza argomenti, analizza `logs/phis*.log`, includendo gli archivi delle sessioni precedenti; per un singolo file, passa il percorso come argomento. I turni annullati vengono esclusi. Le misurazioni raccolte descrivono il PC e la configurazione correnti; non modificano impostazioni o prestazioni.

La verifica proprietario confronta l'account Windows corrente con `owner_windows_user` in `settings.json` (setup.ps1 vi registra l'utente corrente; in questa installazione è `mirko`; vuoto = controllo disattivato); se non corrisponde tenta di bloccare la workstation e non avvia il microfono. Questo non è riconoscimento della voce: se qualcuno usa la sessione Windows di Mirko, Phis non sa distinguere quella persona da Mirko. Per proteggerti, blocca Windows quando ti allontani. Sentinel può essere disattivato da `config.py`.

La mappa completa dei moduli e di tutte le funzioni è in `FUNZIONI_PROGETTO.md`; lo stato di avanzamento in `STATO.md`; le scelte hardware in `limiti_hardware_e_scelte_phis.md`.

Le letture e scritture sono circoscritte alla cartella dell'app e alle cartelle personali Documenti, Desktop, Download, Immagini, Musica e Video, oltre a Documenti, Desktop e Immagini di OneDrive quando configurati. La politica completa e le soglie sono in `SECURITY_POLICY.md`.

## Spostare la cartella

Arresta Phis e sposta o copia **l'intera** cartella `phis-local`, inclusi `models`, `.cache`, `logs` e `settings.json`. I percorsi del progetto sono relativi alla cartella, ma l'ambiente virtuale Python e il collegamento Desktop di Windows non sono portabili da soli. Nella nuova posizione fai doppio clic su **Ripara dopo spostamento.vbs**. La procedura ricrea `.venv` e il collegamento Desktop; conserva il vecchio ambiente in `.venv-backup-*` e lascia intatti modelli, impostazioni, log e file. Può usare la cache dei pacchetti oppure richiedere Internet per reinstallare le dipendenze. Il risultato compare in una finestra e nel log `logs/riparazione-spostamento.log`.

## Rimozione

    .\uninstall.ps1

Poi elimina la cartella `phis-local`. Il programma rimuove il proprio tag Ollama; Ollama come applicazione resta installato. Se il modello base era già presente prima del setup, non viene rimosso.

La rimozione automatica accetta solo `phis-uncensored` e
`phis-uncensored:latest`. Per nomi personalizzati o basi temporanee, controlla
i marker e gestisci i tag manualmente.
