# Phis Local — richieste e piano di lavoro

> **Documento storico** — per lo stato attuale vedi `STATO.md` e `FUNZIONI_PROGETTO.md`.
> Molte voci qui descritte come "in codice, da verificare" o "pianificate" sono state
> implementate o superate (UI web `launcher_web.py` + Mini-Phis, router schermo
> OCR/Vision, system tray, tool `open_url`/`list_open_windows`, error memory);
> il redesign Tkinter/ttk citato è stato sostituito da pywebview.

Questo file raccoglie le funzionalità richieste per Phis e ne conserva lo stato. La priorità attuale è ridurre i tempi di risposta e migliorare la UI; gli altri interventi restano pianificati e non vanno considerati già implementati.

## Priorità attuale

### 1. Ridurre la latenza

- **In codice, da verificare sul PC:** precaricare Whisper e Piper in background all'avvio, entrambi su CPU, per evitare parte del costo del primo utilizzo.
- **In codice, da verificare sul PC:** impostare a 0,40 secondi la pausa VAD iniziale prima della trascrizione. Chi ha già un `settings.json` mantiene il valore salvato e può cambiarlo in Impostazioni.
- **Implementato:** il registro tecnico e la UI mostrano i tempi recenti di ASR, Ollama, Piper e turno completo.
- **In codice, da verificare sul PC:** controllare la disponibilità di Ollama prima della richiesta e mostrare un errore chiaro entro il timeout breve del controllo locale, invece di attendere il timeout lungo della chat.
- **In codice, modalità rapida:** limitare la risposta a 192 token e inviare al modello gli ultimi 6 messaggi di cronologia (3 turni); modalità precisa mantiene 384 token e 8 messaggi.
- **Già disponibile:** modalità rapida, Whisper `base` CPU int8 con beam 1, keep-alive Ollama configurabile e precaricamento di Ollama.
- **In codice, da verificare sul PC:** Ollama invia i frammenti di testo in streaming; Piper riceve frasi complete in un worker parallelo e riproduce mentre Ollama continua. `tool_calls` restano separati dal testo mandato a Piper; prima del dispatch viene annullata l'eventuale coda provvisoria e restano attive le stesse conferme.
- **In codice, da verificare sul PC:** il pulsante Ferma chiude la risposta HTTP in streaming e interrompe Piper; la coda conclusa riattiva il microfono solo dopo aver riprodotto l'ultimo frammento.
- **In codice, da verificare sul PC:** la UI aggiorna un solo messaggio assistant durante la generazione; il testo dei turni intermedi con strumenti viene rimosso e sostituito dalla risposta conclusiva.
- **Implementato in codice, da misurare sul PC:** per ogni richiesta riconosciuta viene scritta una riga `PHIS_TURN_METRIC` senza testo utente. Registra fine del parlato, attesa VAD, ASR, preparazione/controllo GPU, primo output e fine Ollama, primo audio Piper, fine turno. `analyze_metrics.py` calcola mediana e valore peggiore per fase. Non sono state introdotte ottimizzazioni.
- Il valore di latenza va misurato sul PC reale. Non fissare obiettivi in millisecondi senza misurazioni comparabili.

### 2. Ridisegnare la UI desktop

- **Implementato e verificato visivamente il 17/12/2026:** stile scuro viola/indaco, sidebar Home/Impostazioni/Info, pannello di stato microfono, azioni principali, schede custom Conversazione e Registro tecnico, pagina Impostazioni e pagina Info.
- **In codice, da verificare sul PC:** attivare la consapevolezza DPI per monitor su Windows e aumentare dimensioni di finestra, testo e controlli per una resa più nitida; riavviare il launcher perché la consapevolezza DPI si applica alla creazione del processo/finestra.
- **In codice, da verificare con il backend attivo:** mostrare gli stati ricevuti dal backend e animare l'indicatore solo quando il microfono risulta effettivamente attivo o il VAD rileva voce.
- **In codice, da verificare con il backend attivo:** mostrare lo stato reale di caricamento dei motori e le ultime misurazioni di latenza quando disponibili.
- Il controllo visivo ha lasciato il microfono spento; trascrizione, modelli e azioni non sono stati avviati.
- **In codice, da verificare sul PC:** selezione del dispositivo audio, guadagno digitale regolabile (0,50×–3,00×), soglia VAD regolabile (0,20–0,75), test di 2 secondi con RMS/picco/clipping in memoria. Il guadagno amplifica anche il rumore; i campioni del test non vengono salvati.
- Il redesign usa Tkinter/ttk e non aggiunge dipendenze grafiche.

## Funzionalità richieste per le fasi successive

### 3. Controllo pratico del PC

- Rendere semplice chiedere a Phis di aprire applicazioni e siti, cercare/leggere file, scrivere file e digitare testo nelle app.
- Ampliare la copertura degli strumenti in modo modulare, con percorsi consentiti, livelli di permesso e conferme chiare. “Fare tutto” non deve trasformarsi in esecuzione arbitraria di comandi o accesso senza limiti.
- Instradare gli accessi locali e le azioni attraverso un controllo di autorizzazione coerente; verificare anche i percorsi rapidi che oggi aggirano il dispatcher.
- Mantenere `ALLOW_DESTRUCTIVE = False` finché non viene progettata una protezione separata e verificabile per le azioni distruttive.

### 4. Proprietario, ospiti e voce

- Il controllo dell'account Windows di Mirko è già presente, ma non riconosce chi sta parlando all'interno di quella sessione.
- Aggiungere, come filtro aggiuntivo facoltativo, un modulo di speaker verification CPU-only: enrollment, verifica, calibrazione della soglia e cancellazione del profilo dalla UI.
- Salvare solo embedding vocali nella cartella del progetto; non salvare registrazioni audio grezze. Trattare embedding e punteggi come dati sensibili e non usarli come autenticazione forte.
- Se la voce non è riconosciuta o il campione è insufficiente, consentire solo una lista esplicita di risposte generiche e funzioni non sensibili; negare scrittura, digitazione, gestione processi e accesso a dati personali.
- Verificare anche la voce che pronuncia una conferma di livello 2. La verifica vocale non deve mai riabilitare il livello 3 né sbloccare Windows.
- Scegliere un runtime e un modello che usino esplicitamente CPU, con zero provider CUDA. La soglia va calibrata con registrazioni di prova sul microfono reale.

### 5. Microfono e conversazione

- Mantenere indicatore chiaro di microfono spento/attivo, voce rilevata, elaborazione, risposta e errore, basato sui marker reali del backend.
- Mantenere la sessione configurabile che permette di continuare senza pronunciare di nuovo “Phis”; è già prevista dal timeout di follow-up.
- In futuro valutare un indicatore del livello audio in ingresso, purché provenga da misure effettive e non da un'animazione presentata come sensore.

### 6. Impostazioni e facilità d'uso

- Conservare la gestione GUI delle modalità rapida/precisa, timeout della sessione, keep-alive Ollama, selezione audio, guadagno e sensibilità/pausa VAD.
- Aggiungere impostazioni GUI per eventuale verifica vocale ed enrollment/test solo quando supportati dal backend.
- L'uso quotidiano deve partire dal collegamento Desktop e dalla UI, senza richiedere CMD/PowerShell.

### 7. Cartella spostabile e affidabilità

- Conservare modelli, impostazioni, log, profili e cache all'interno della cartella del progetto quando possibile; risolvere i percorsi in modo relativo alla posizione attuale.
- Mantenere e verificare la procedura “Ripara dopo spostamento” per ricreare l'ambiente virtuale e il collegamento Desktop senza perdere dati.
- Consolidare l'installazione e gli errori già incontrati con dipendenze, download da PyPI, creazione del modello Ollama, runtime CUDA non valido e avvio dal collegamento.
- Prima di dichiarare completato un intervento, verificarlo sul PC Windows e aggiornare qui lo stato e le eventuali limitazioni.

## Funzioni già presenti nel progetto

- Launcher desktop con avvio/arresto, blocco Windows, guida, registro e Impostazioni.
- VAD Silero, trascrizione faster-whisper CPU int8, Ollama locale e sintesi Piper CPU.
- Sessione vocale di follow-up senza ripetere la wake word.
- Strumenti locali con permessi a livelli, conferme per le modifiche e azioni distruttive disabilitate.
- Controllo dell'account Windows e script per riparare il progetto dopo uno spostamento.

## Regole di aggiornamento

- Aggiornare lo stato qui quando una funzionalità viene implementata o verificata.
- Distinguere sempre “implementato nel codice” da “provato sul PC”.
- Non segnare come completata una funzione che è soltanto descritta in questo documento.
