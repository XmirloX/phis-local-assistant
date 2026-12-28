# Stato del progetto Phis Local

## Correzioni successive alla verifica dell'interfaccia

- Normalizzate le geometrie legacy del Mini-Phis e separata l'altezza
  della card dalla barra chiusa. Barra compatta, grip dedicati, stati del
  microfono, anteprima schermo, copia, stop e conferme sono aggiornati.
- La chat impedisce invii aggiuntivi durante un turno, preservando le
  conferme esplicite. Migliorati indicatori, accessibilità, focus del
  dialogo, formattazione e anteprima condivisa delle animazioni.
- Aggiunti test per geometria, streaming, conferme e tastiera del Mini-Phis.
  La verifica visiva su WebView2 e il ridimensionamento nativo restano da
  provare su Windows.

## Interfaccia web e controllo dei turni

- Completati nel codice i controlli di stop e conferma per azione nella
  finestra principale e in Mini-Phis, con identificatori per singolo turno
  e singolo passaggio di conferma. La conferma vocale e scritta resta attiva.
- Corretti il ripristino del contesto schermo, la gestione delle catture
  concorrenti, il passaggio tra schede e il ripristino della bozza in caso
  di invio non riuscito. Aggiunti rendering testuale limitato, copia,
  suggerimenti iniziali e invio multilinea.
- Aggiunti controlli di accessibilità, riduzione del movimento, indicazione
  delle impostazioni non salvate, stato locale di Ollama, conferma prima
  della rimozione di un fatto e avanzamento del tuning.
- Il protocollo aggiunge eventi di turno e conferma e file di controllo
  associati a identificatori in `.runtime/`. I messaggi precedenti restano
  disponibili. Lo stop non può invertire un'azione già eseguita.
- Verificati con test automatici i controlli locali e il parser testuale.
  La suite Python conta 226 test superati e il parser 2 test Node superati.
  Sono passati anche compilazione Python, controllo sintattico JavaScript
  e controllo statico degli ID HTML. La resa visiva, lo stop durante audio
  reale e le scale Windows richiedono ancora una prova interattiva.
- La rimozione dei fatti richiede conferma e resta nello storico delle
  modifiche. Non è stato aggiunto un pulsante per ripristinarli.

Aggiornato il 20 dicembre 2026.

## Obiettivi attuali e piano proposto

Questi interventi sono pianificati. Le soglie definitive dipendono dalle misure sul PC.

| Priorità | Intervento | Verifica |
| --- | --- | --- |
| 1 | Misurare latenza fine parlato → primo audio, ASR, VAD, Ollama, Piper ed esecuzione per tipo di turno | Mediana e P95 su un insieme ripetibile, a caldo e a freddo |
| 2 | Migliorare la cattura vocale con calibrazione, pre-roll, segmentazione e confronto dei modelli Whisper CPU | Trascrizioni di prova con parole mancanti, WER e tempo ASR |
| 3 | Valutare risposte e scelta degli strumenti su casi italiani rappresentativi | Correttezza, richieste riuscite, errori e conferme |
| 4 | Rendere i lavori in background interrompibili e limitare code, timeout e tentativi | Test di arresto, guasti e recupero |
| 5 | Ampliare le azioni locali con strumenti tipizzati e permessi espliciti | Test su documenti e app fittizi, conferme e verifica dell’esito |
| 6 | Migliorare il tuning controllato con baseline comparabili, valutazione e rollback | Nessun cambiamento automatico a codice o permessi, regressioni bloccate |

L’accesso a nuove cartelle, tipi di documento, rete o azioni di sistema richiede una decisione esplicita. Le ricerche web richiedono connessione e possono trasmettere la query al motore scelto.

## Piano approvato — prima modifica alla cattura vocale

- La cattura conserva il blocco restituito da PortAudio dopo un overflow e avvisa che campioni precedenti potrebbero mancare.
- Il VAD usa la soglia configurata per iniziare e una soglia inferiore di 0,15 per mantenere la voce, con minimo 0,10. Dopo la chiusura conserva fino a circa 120 ms di coda per Whisper. L’attesa viene arrotondata per eccesso al blocco audio.
- Verificare su microfono reale le parole perse e i tempi prima e dopo. Il rumore può prolungare un segmento con la soglia di mantenimento più bassa. Non sono ancora disponibili misure reali del beneficio.
- `analyze_metrics.py` mostra anche il P95 interpolato per fase, oltre a mediana e massimo. Per confronti attendibili servono campioni omogenei e sessioni separate a caldo e a freddo.
- Il tuning dei nuovi esperimenti confronta solo turni con lo stesso ingresso, percorso, uso dello schermo e tipo di latenza. Se mancano turni comparabili attende altri campioni. Gli esperimenti già avviati mantengono il comportamento precedente. Non distingue ancora sessioni a caldo e a freddo.
- Il worker vocale libera i chiamanti anche se lo stack audio non si avvia. L’arresto interrompe l’attesa del parlato; un worker ancora attivo impedisce l’avvio di un secondo stream. Il caso è verificato con errori simulati.
- Le chiamate agli strumenti con argomenti JSON malformati o non oggetto vengono rifiutate prima del dispatcher. Il modello riceve un errore strutturato e può correggere gli argomenti. Verifica con dispatcher simulato.
- La suite golden rifiuta risposte vuote e chiamate agli strumenti, anche se contengono la parola attesa. Il confronto testuale resta basato su parole attese e non dimostra da solo la correttezza fattuale.
- Restano in corso la valutazione comparabile di latenza e comprensione, e da affrontare le successive priorità della tabella.

## Correzioni dopo l’audit

- A1/A10 separano il testo delle conferme dal contesto allegato, preservano gli eventi estranei e mostrano l’anteprima nello stato della UI.
- A2/A3 danno precedenza ai turni interattivi e rifiutano suite golden vuote o non valide.
- A4/A5 evitano il ripristino indiscriminato degli appunti e inviano le immagini OCR in memoria a PowerShell.
- A6/A7 salvano il cursore di consolidamento e mantengono l’offset se l’estrazione non è valida.
- A8/A9 gestiscono impostazioni UTF-8 danneggiate e ancorano il parsing dei marker all’inizio della riga.
- A11 limita la rimozione automatica al tag predefinito. I tag personalizzati e le basi temporanee richiedono verifica manuale.
- P3–P9 e A12 includono una breve cache della verifica di residenza GPU, un budget stimato per lo storico, polling adattivo, metriche raggruppabili e inizializzazione audio differita in modalità chat.
- Le verifiche automatiche usano simulazioni. L’OCR Windows, il microfono, la GPU e Ollama richiedono ancora una prova reale.

## Fase 2 — Sicurezza

- B2 limita le scritture dei tool a documenti TXT e CSV consentiti fuori dal progetto e blocca la rimozione ricorsiva di cartelle.
- I bypass verificati sono stati ridotti con controlli su argomenti, percorsi VS Code, URL e conferma della digitazione.
- B1 limita PowerShell a operazioni di lettura esplicite con argomenti ammessi.
- B8 blocca gli avvii batch diretti e i collegamenti con riferimenti batch rilevabili.
- La suite automatica usa dati fittizi. Restano da verificare su Windows i comportamenti reali delle integrazioni. I limiti dei collegamenti e della digitazione sono descritti in `SECURITY_POLICY.md`.
- B4 e B16 restano in attesa di una decisione sul protocollo.

## Fase 2 — Blocco 1

- B3 interrompe il turno quando il modello supera il limite di strumenti.
- B6 conferma il consumo degli eventi della coda anche in caso di errore di scrittura.
- B5 salva il contesto Ollama nelle impostazioni validate. Il valore predefinito è 8192, con 4096 selezionabile dal tuning.
- B7 interrompe anche l’attesa degli header HTTP quando il socket è disponibile.
- B10 serializza il salvataggio delle impostazioni su Windows e unisce gli aggiornamenti ai valori su disco.
- B11 trattiene i frammenti ambigui di JSON fino alla classificazione del messaggio.
- B15 evita l’apertura iniziale del microfono in modalità solo chat.
- B13 isola gli errori del monitor finestre dal polling del registro.
- B14 chiude normalmente la finestra se il tray non è disponibile. `pystray` resta opzionale.
- Test automatici eseguiti con dati fittizi. Microfono, GPU, tray e Ollama reali restano da verificare.

Le note storiche sotto riportano risultati e valori precedenti. Il badge del contesto usa il valore fornito dal backend, con 4096 come fallback del frontend.

## Fatto
- **GUI e DPI (`launcher.py`, `requirements.txt`)**: migrato a `customtkinter==6.0.0` (installato in `.venv`), corretti `\\n` nel parsing log e streaming (`PHIS_CHAT`, `PHIS_CHAT_DELTA`, `PHIS_CHAT_RESET`), bolle chat auto-dimensionate, stato vuoto con 3 esempi, sidebar allargata (`Impostazioni` senza a capo), scrollbar scure, barra di stato in basso leggibile e verifica alle scale 100%, 125% e 150%.
- **Backend e diagnostica ASR (`main.py`, `audio_io.py`, `config.py`)**: pre-roll VAD a `0.30` s (`320` ms), calibrazione microfono in RAM con proposta guadagno/soglia anti-clipping, controllo cambio/scollegamento dispositivo e conferma esplicita prima del salvataggio; `_transcribe()` spostato su thread dedicato `_asr_worker` tramite `_asr_queue` per non bloccare `stream.read()` e configurato con `initial_prompt` e `hotwords` da `ASSISTANT_NAME` / `WAKE_WORDS`; frasi senza wake word registrate nel Registro tecnico (`[ASR ignorato]`) senza sporcare la chat.
- **Hardening e script (`config.py`, `tools.py`, `start.ps1`, `setup.ps1`, `FUNZIONI_PROGETTO.md`)**: validazione `vad_silence_seconds` su `bool`/NaN, whitelist `_READ_ONLY_PS` case-insensitive, protezione di tutte le radici in `delete_path`, controllo import `pyperclip` negli script PowerShell e documentazione aggiornata.

- **Scelta modello Whisper (`config.py`, `launcher.py`)**: nuova impostazione `whisper_model` (`base`/`small`, CPU int8) selezionabile in Impostazioni; `small` viene scaricato al primo uso in `models/whisper`.

- **Animazioni UI (`ui_animations.py`, `launcher.py`, `config.py`)**: scheduler `after()` unico a ~60 fps con delta-time (`perf_counter`) ed `ease_out_cubic`; tween interrompibili per nome; microfono su Canvas nativo (`MicIndicator`: anello pulsante, barre onda, gancio rotante — solo `coords()`/`itemconfig()`, oggetti creati una volta); pillola attiva nella sidebar che scivola con tween; hover colore fluido (`lerp_color`) su nav/utility/Avvia/Ferma; stop a finestra minimizzata o stato fermo (il loop si autosospende); opzione "Riduci animazioni" (`reduce_motion`) in Impostazioni. Navigazione pagine istantanea via `tkraise()` su frame persistenti. Enumerazione microfoni in thread con `after(0)`.

- **Filtro allucinazioni ASR (`main.py`)**: `_is_repetitive_hallucination()` scarta trascrizioni con una parola dominante >60% (≥12 parole), tipiche ripetizioni di Whisper su rumore (es. "Phis, phis…" per 20 s); registrate come `[ASR ignorato]`.
- **Transizione pagine (`launcher.py`)**: sostituita la dissolvenza con una sottile barra accento che attraversa l'alto del contenuto in ~200 ms (con `relwidth`, compatibile col vincolo CustomTkinter su `place()`).
- **Fix avvio launcher**: `place(width=…, height=…)` non è supportato dai widget CustomTkinter e faceva crashare `launcher.py` (collegamento Desktop muto); corretti `_page_bar` e `_mic_bars` con dimensioni da costruttore/`relwidth`.
- **Rifinitura UI (`launcher.py`)**: logo e titolo derivati da `ASSISTANT_NAME`, barra accento sullo stato nel pannello microfono, padding contenuto più ampio, bottoni con angoli 14, titolo stato 17, combo Impostazioni più larghe, bolle chat arrotondate a 18.

- **Chat digitabile e scroll (`launcher.py`, `main.py`, `config.py`)**: casella di testo + "Invia" in fondo alla Conversazione; i messaggi passano da `.runtime/chat-inbox/*.json` (scrittura atomica) a `_typed_request_watcher` che li accoda come eventi `typed` ed esegue `run_turn()` — stesso pipeline dei comandi vocali (Ollama, strumenti, conferme, risposta parlata). Fix scroll: `_scroll_chat_bottom()` imposta `scrollregion` da `bbox("all")` e poi `yview_moveto(1.0)` — il binding `<Configure>` di `CTkScrollableFrame` non aggiorna la regione in modo affidabile.
- **Chat scritta autonoma**: inviare un messaggio a Phis spento lo avvia automaticamente in modalità chat (`PHIS_CHAT_ONLY=1`): microfono bloccato (`_mic_locked` in `AudioEngine`, controllato con `_muted` in cattura/VAD/ASR), Whisper non precaricato, stato "Chat pronta". `_request_confirmation` accetta conferme digitate e usa prompt "scrivi" quando il microfono è bloccato. Test verificati: conferme typed sì/no e doppia conferma, auto-avvio con flag env.
- **Toggle microfono live**: switch "Microfono" nella barra schede → file `.runtime/mic-locked` → `_mic_mode_watcher` (0,25 s) in `main.py` applica lock/unlock senza riavvio e rispecchia lo stato con CHATMODE/READY; la preferenza sopravvive a Ferma/Avvia (letto in `start_phis` e `main()`).
- **Messaggi digitati**: `_typed_command()` toglie "Phis"/"fis"/"fìs" in testa/coda ("ciao phis" → "ciao"); `SYSTEM_PROMPT` vieta strumenti per saluti/domande generali; `_smalltalk_reply()` risponde deterministicamente a saluti/ringraziamenti/presentazione senza Ollama né strumenti.
- **Modello Ollama selezionabile**: pillola combo nella barra chat (accanto a "Invia") + combo in Impostazioni, var condivisa → sincronia immediata; il cambio salva subito e `_settings_watcher`/`config.refresh_user_settings()` lo applicano al backend entro ~1 s, senza riavviare (la richiesta in corso non si rompe).
- **Scroll chat**: auto-scroll smart (solo se vicini al fondo o messaggio utente), tween smooth 0,28 s interrompibile con rotellina, `scrollregion` riallineata dopo `update_idletasks()`; rotellina già ricorsiva via `CTkScrollableFrame`.
- **Fix thread-sicurezza UI**: `after(0)` dai worker thread falliva silenziosamente; `_post_ui`/`_drain_ui_queue` instradano le callback UI sulla coda del poll — sistemati test microfono, calibrazione, dispositivi audio e modelli.
- **Nuova UI pywebview (`launcher_web.py` + `ui/`)**: frontend HTML/CSS/JS moderno che sostituisce CustomTkinter come interfaccia desktop (launcher.py resta come fallback). Stessa architettura: `main.py` è un sottoprocesso con stdout → `logs/phis.log`; `Api` (js_api) espone chat, start/stop, mic switch, impostazioni, modelli Ollama, dispositivi audio, test microfono, calibrazione a due fasi, apertura cartelle; eventi `PHIS_*` inoltrati al JS via `window.evaluate_js`. Lanciata con `.venv\Scripts\python.exe launcher_web.py` (richiede `pywebview`, installato).
- **Collegamenti Desktop**: `Phis.lnk` → `pythonw.exe launcher_web.py` (nuova UI, default); `Phis Classic.lnk` → `pythonw.exe launcher.py` (fallback CustomTkinter). Verifiche: `node --check ui/app.js` OK, `Api` testata headless (get_state, send_chat→inbox, set_mic_enabled, save_settings, parsing righe PHIS_*), avvio reale finestra senza errori.
- **Navigazione pagine (`launcher.py`)**: Home/Impostazioni/Info e Conversazione/Registro sono frame persistenti impilati nella stessa cella; il cambio è `tkraise()` puro → nessun flicker, nessun ridisegno, nessuna animazione di transizione (la precedente "tenda" `_curtain_transition` è stata rimossa perché rivelava il repaint progressivo dei widget).
- **Layout stile app (`launcher.py`)**: nessuna topbar; la scheda stato in Home contiene microfono animato, stato live, pulsanti Avvia/Stop ed etichetta dispositivo audio; sidebar con navigazione e in basso Blocca PC, Registro, Guida. Senza topbar la chat ha ~56 px in più in altezza. Polling inbox chat a 0,12 s.
- **Transizioni**: nessuna animazione di cambio pagina/scheda (vedi voce Navigazione); restano le micro-animazioni di stato (microfono, pillola sidebar, hover bottoni) gestite da `ui_animations.Scheduler`.
- **Micro-animazioni web UI (`ui/styles.css`, `ui/app.js`)**: animazioni solo su `transform`/`opacity`/colori: `msg-in` sulle bolle, pulse-ring sull'orb verde, typing-dots agganciati a `processing`/`executing`, pillola `.nav-indicator` scorrevole 320 ms, cross-fade `.page`, stagger card, `scale(.97)` sui bottoni, glow `:focus-within` input; `prefers-reduced-motion` + toggle "Riduci animazioni".
- **Contatore token e avviso contesto (`main.py`, `launcher_web.py`, `ui/`)**: `PHIS_TOKENS` con conteggi reali Ollama (`prompt_eval_count`/`eval_count`); badge `~N / 4096` in status bar (stima frontend + valore reale quando disponibile), soglie 70/85%, banner "Nuova chat" a ≥85%; `Api.new_chat()` → `chat_reset` + `.runtime/chat-reset.requested` → `history.clear()` nel backend.
- **Tool call mascherate da testo (`main.py`)**: `_disguised_tool_call()` riconosce `{"name","arguments"}` nel content (anche in fence ```` ```json ```` e con chiave `parameters`, `json.loads(strict=False)` per newline letterali); nomi noti → vere tool call con conferme, nomi inventati → retry della richiesta con `with_tools=False` (`retried_plain`) così il modello risponde in chat.
- **Silenzio in modalita chat (`audio_io.py`)**: con `_mic_locked` attivo `begin_speech_stream()` non avvia Piper e `queue_speech_sentence()` scarta le frasi — nessun TTS per risposte/conferme; il worker si ferma a meta' riproduzione se il mic viene bloccato.
- **Registro tecnico azzerato (`launcher_web.py`, `ui/app.js`)**: evento `log_clear` emesso da `new_chat()` e `start()` svuota `#logPanel` a ogni nuova chat/avvio (separato da `chat_reset` per non cancellare il log a meta' turno).
- **Spaziature Home (`ui/styles.css`)**: `.home-tabs` distaccata con padding, fondo leggero e divisoria hairline; `.chat-messages` con padding verticale e `gap: 14px`.
- **Tool file tipizzati (`tools.py`, `config.py`)**: aggiunti `list_dir`, `read_file_range` (offset/max_lines, UTF-8→cp1252) e `replace_in_file` (sostituzione univoca, fallback CRLF, scrittura atomica); `SYSTEM_PROMPT` include OS Windows, cwd e preferenza per i tool tipizzati.
- **Memoria errori (`error_memory.py`, `main.py`)**: `.runtime/lessons.json` con classificazione deterministica dei fallimenti tool (6 tipi) e iniezione di max 3 regole pertinenti nel system prompt; log `PHIS_TOOL`/`PHIS_TOOL_RESULT`/`PHIS_LESSON` nel Registro tecnico.
- **Lettura schermo on-demand (`screen_context.py`, `screen_ocr.ps1`)**: pulsante occhio in chat → cattura della finestra usata di recente (tracker foreground senza acquisizione screen); prova testo selezionato via Ctrl+C con backup appunti, poi OCR `Windows.Media.Ocr` via PowerShell (PrintWindow ctypes + fallback ImageGrab), tutto su CPU senza VRAM; contesto in `<screen_context>` marcato non attendibile, max 4000 char.
- **Mini-Phis (`launcher_web.py`, `ui/mini.html|mini.css|mini.js`)**: barra galleggiante pywebview opaca scura (`frameless`, `on_top`, `resizable`, `background_color=#141b2d`), 460×58 di default, niente trasparenza; input chat, mic, occhio "Leggi schermo" (stati busy/captured + anteprima in card), badge LIVE e badge analisi OCR/Vision, card risposta streaming, grip resize manuale con geometria in `.runtime/mini-geometry.json`; `Esc`/`×` nasconde, hotkey globale porta il focus; eventi condivisi con la finestra principale via `_emit`.
- **System tray e chiusura in background (`launcher_web.py`, `config.py`)**: icona `pystray` con `assets/phis_icon.ico` (Apri Phis / Mini-Phis / Esci definitivamente); impostazione `close_to_tray` (default True) — la X nasconde la finestra e lascia backend+Mini-Phis attivi.
- **Hotkey globale configurabile (`launcher_web.py`, `config.py`)**: `_GlobalHotkey` con RegisterHotKey/GetMessageW + `set()` a runtime; `_parse_hotkey` (ctrl/alt/shift/win + tasti); default `ctrl+shift+space`; preset e badge di stato in Impostazioni (`mini_hotkey`), `Api.update_mini_hotkey`; log `[HOTKEY]` con GetLastError.
- **Router schermo OCR/Vision (`screen_context.py`, `config.py`)**: `capture_screen_context(user_query, mode, keep_image)` con auto/ocr/vision; keyword visive+esercizi → Vision `moondream` `keep_alive:"0"` (mai residente, max 1024px, prompt trascrizione per esercizi); OCR povero (<80 char o >30% spazzatura) → fallback Vision; pre-check modello e cascata errori su OCR; `_candidate_windows` salta le finestre Phis; `_pick_target`/`_find_window_by_name` per finestre nominate nella query; impostazione `screen_mode`; log `[SCREEN_ROUTER]` con mode/scelta/motivo/via/vision_ms.
- **Anteprima contesto schermo (`launcher_web.py`, `ui/`)**: chip cliccabile in chat principale (modal con finestra/processo/sorgente/caratteri/testo) e icona occhio con anteprima nella card del Mini-Phis; `_pending_screen` conserva la PIL image per upgrade Vision a `send_chat`.
- **Tool `list_open_windows` (`tools.py`, `config.py`)**: enumera le finestre visibili con titolo e processo via `EnumWindows` (livello 1); `_window_row_allowed` esclude le finestre di Phis, i `msedgewebview2.exe` e i pid del launcher; descrizione di `active_window_title` aggiornata (in chat la finestra attiva è Phis).
- **Fast-path "apri" meno rigido + fallback (`main.py`)**: `_COMPOUND_COMMAND` fa bypassare `_application_intent`/`_google_intent` per comandi composti ("apri brave e dimmi cosa vedi" → Ollama); se `open_application` fallisce la richiesta passa comunque a Ollama invece di rispondere con l'errore.
- **Tool `open_url` e igiene risposte (`tools.py`, `main.py`, `config.py`)**: `open_url` (URL o ricerca Google/Brave, livello 1) istradato dal system prompt; `_browser_window_terms`/`_find_open_page_window`/`_focus_window` riusano le finestre browser già aperte invece di duplicare schede; descrizione `type_text` rafforzata + smalltalk per "dimmi/ehi/beh"; `_wake_command` gestisce la wake word in coda ("Come stai, phis?" → domanda reale); `_sanitize_reply`/`_is_tool_call_payload`/`_tool_call_name_args` rimuovono JSON tool-call dal testo risposta e `_disguised_tool_call` ha fallback per JSON con breve prosa.
- **Condivisione schermo senza disturbo (`screen_context.py`, `config.py`, `launcher_web.py`, `ui/`)**: `SCREEN_STEAL_FOCUS=False` → nessun SW_RESTORE/SetForegroundWindow durante la cattura; stato `screen_share` con badge "LIVE" nel Mini-Phis, pallino rosso nel chip, titolo finestra "● Condivisione schermo" e tooltip tray.
- **SCREEN_ROUTER sincrono e badge analisi (`main.py`, `launcher_web.py`, `ui/`)**: `_screen_look_intent` + `_auto_screen_context` eseguono `capture_screen_context` PRIMA di Ollama per "cosa vedi?/che finestra?/sito aperto" (esclusi comandi composti con verbo iniziale); `PHIS_STATUS:SCREEN_ANALYSIS` → evento `screen_analysis` → badge animato "OCR attivo"/"Vision attiva" in app e Mini-Phis (~2.2s).
- **Filtro allucinazioni Whisper (`main.py`)**: `_WHISPER_HALLUCINATIONS` + `_is_whisper_hallucination` scartano "Sottotitoli a cura di…", "Grazie per la visione", "You" ecc. prima di Ollama.
- **Test unitari (`tests/test_routing_tools.py`)**: 26 test unittest per `_window_row_allowed`/`list_open_windows`, `_application_intent`/`_google_intent`, `_query_app_words`, `_wake_command`, `_sanitize_reply`, `_screen_look_intent`, `_is_whisper_hallucination`, `_browser_window_terms`, `open_url` — `python -m unittest tests.test_routing_tools`.
- **Contratto errori e marker pipeline (`tools.py`, `main.py`, `launcher_web.py`)**: `ToolError(code, retryable)` + `ToolResult` (`status/data/error_code/details/retryable`, `to_model_text()`) + `dispatch_tool_structured()` che non solleva mai eccezioni; `PHIS_TOOL_ERROR` con turno/tool/code/retryable; marker `ROUTING`/`SYNTHESIZING`/`EXECUTING <tool>`/`TURN_ERROR` verso lo status-orb UI.
- **Contesto Ollama 8192 (`config.py`, `Modelfile`, `setup.ps1`)**: `OLLAMA_CONTEXT=8192` (era 4096) passato come `num_ctx` in entrambe le chiamate `/api/chat`; `Modelfile` rigenerato con `ollama create` (`PARAMETER num_ctx 8192`); `setup.ps1` eredita il valore da `setup_support.py` senza edit. Misure: fisso ~1.9k tok (46%→23% di ctx), VRAM ~invariata, ~6.3k tok liberi per storico/OCR/tool.
- **Diagnostica token (`tools/debug_tokens.py`, `tools/bench_prompts.py`)**: misure A/B/C (solo user / +system / +tools), pesi dei 17 schemi, chat lunga, matrice ctx×modello, variante FA+KV q8_0, benchmark classifier/bundle/warm-up/prompt — usati per tarare le scelte seguenti.
- **Prefisso stabile per la cache KV (`main.py`)**: `error_memory.prompt_section()` spostato dal system prompt in `<error_rules>` in coda all'ultimo messaggio user; system prompt e schemi tool byte-identici tra i turni.
- **Storico a taglio di blocchi (`main.py`)**: niente più `history[-8]` scivolante — si invia tutto lo storico e si taglia una volta solo oltre 16 messaggi (precisa) / 12 (rapida) riducendo a 8 / 6; il prefisso resta stabile per N turni e la cache KV colpisce.
- **Prompt compattato (`config.py`, `tools.py`)**: `SYSTEM_PROMPT` e descrizione `open_url` accorciati (~−330 tok/turno) dopo gate a temperature produzione 0.35 × 5 ripetizioni: parità tool corretti su tutti e 3 i modelli.
- **Tool calling modulare (`tools.py`, `config.py`, `main.py`, `settings.json`)**: `needs_tools()` (classifier smalltalk vs azione, 0 falsi negativi su set di 56 frasi), `select_bundle()`/`bundle_schemas()` (4 bundle deterministici web/files/apps/system, fallback a tutti i tool), `schemas_for_command()`; `tools_mode` in settings.json (`all|classifier|bundles|off`) + `tools_mode_overrides` per modello + flag `tool_classifier`/`tool_bundles`; attualmente `bundles` globale con `qwen2.5-coder:3b → off`. `_ollama_chat*` accettano `tool_schemas`/`num_predict`; `turn_schemas` calcolato una volta per turno e riusato nel loop.
- **Warm-up reale (`main.py`)**: `_warm_ollama_model` invia `SYSTEM_PROMPT` + `TOOL_SCHEMAS` con `num_predict=1` (prima era chiamata vuota senza tools): scalda anche la prefix cache KV; TTFT misurato 11-14s a freddo → 2-4.5s dopo warm-up; stesso `_require_gpu_headroom` e thread daemon.
- **Test (`tests/test_router_and_errors.py`)**: 7 nuovi test per classifier/bundle/mode/override — suite totale 42 test verdi.
- **Apertura app generica `open_app` (`tools.py`, `config.py`, `main.py`, `app_aliases.json`, 20/12/2026)**: motivazione — "apri Esplora file" produceva una risposta inventata da Ollama perché le app erano hardcoded in `ALLOWED_APPLICATIONS`/`_APP_ALIASES`/`_APP_URIS` e i fallimenti ricadevano sulla chat. Ora un unico strumento `open_app` normalizza il nome (minuscolo, accenti e articoli rimossi), risolve alias da `app_aliases.json` (validato all'avvio, warning `PHIS_STATUS:WARNING` + fallback ai default), App Paths nel registro ed eseguibili (PATH/System32/WindowsApps), e infine il menu Start a indice unico; i match approssimati tornano solo come `candidati` e richiedono conferma — mai apertura su ipotesi. `open_app` ritorna `{ok, app, message, error, error_kind, candidates}` e logga `PHIS_APP_REQUEST` (transcript, nome, esito, app, errore, candidati) a ogni tentativo; `open_application` è il wrapper per il tool LLM con `ToolError` onesto. Bug corretti: `_APP_URIS["esplora file"]="file:///"` sostituito da `explorer.exe`; `mspaint.exe`/`write.exe` assenti su Win11 → `ms-paint:` e rimozione WordPad. Flag `fastpath_apps` rimosso: nessun "apri X" semplice passa più da Ollama.
- **Filtro anti-JSON pre-TTS (`main.py`, 20/12/2026)**: motivazione — un JSON di tool call (`{"name":"list_dir",...}`) veniva letto ad alta voce da Piper perché lo streaming inviava le frasi a TTS prima del parsing finale. `_is_tool_call_text` + `_JsonSpeechGuard` scartano frasi/tool-call JSON e frammenti con graffe sbilanciate prima di `queue_speech_sentence`; `_sanitize_reply` resta per chat/storico.
- **Test (`tests/test_routing_tools.py`, 20/12/2026)**: 22 nuovi test (open_app, alias JSON, normalizzazione, mai-apertura-su-approssimato, `_JsonSpeechGuard`, `_is_tool_call_text`) — suite 64 test verdi; verifica manuale `open_app("esplora file")` ha aperto Explorer con `PHIS_APP_REQUEST ok=true`.
- **Catalogo azioni deterministiche (`app_actions.py`, `app_actions.json`, `main.py`, 20/12/2026)**: motivazione — estendere il modello "solo esito reale dello strumento" da `open_app` alle azioni sulle app più usate, così Phis esegue azioni affidabili senza passare da Ollama. `match_intent()` riconosce frasi (con varianti di trascrizione da `app_actions.json`) e instrada a 22 azioni registrate: pagine `ms-settings:` (wifi/bluetooth/audio/schermo/aggiornamenti/app/privacy/rete/batteria/account…), browser Brave/Chrome/Edge/Firefox (apri, ricerca `cerca X su <browser>`, `apri <browser> e cerca X` ora deterministico, nuova scheda, finestra privata, URL/siti noti in un browser specifico — con riuso finestra come `open_url`), Spotify (apri, `spotify:search:` per "cerca X su Spotify", tasti multimediali play/pausa/avanti/indietro/volume/muto via `keybd_event`, "riproduci X" → onesto: apre la ricerca, non il brano), VS Code (`code`/`code -n`/`code <progetto>` con progetti noti configurabili e ricerca cartelle sotto le radici consentite), Discord (`discord://` fallback), Teams (`ms-teams:`/`msteams:` + link meetup-join). Ogni azione ha livello permessi 1-3 (conferma vocale via `_request_confirmation` per 2-3) ed `execute()` logga `PHIS_APP_REQUEST` esteso (`tool:"app_action"`, action, transcript, ok, app, errore); risultati `{ok, azione, messaggio, errore}` — mai fallback inventato, JSON non valido in `app_actions.json` → `PHIS_STATUS:WARNING` + default interni.
- **Test (`tests/test_app_actions.py`, 20/12/2026)**: 31 nuovi test (matching frasi, esecuzione con URI/tasti/Popen simulati, onestà errori, fallback config) — suite 95 test verdi; verifica manuale reale: impostazioni wifi/aggiornamenti/schermo, ricerca Spotify, `outputs` in VS Code, finestra privata Chrome, "apri brave e cerca il meteo" — tutti `PHIS_APP_REQUEST ok=true` senza chiamata Ollama.
- **Memoria persistente utente (`memory_store.py`, `main.py`, `launcher_web.py`, `ui/`, 20/12/2026)**: nuovo modulo `memory_store.py` con dati solo sotto `data/` (mai fuori da PHIS_ROOT, nessuna rete): `profile.json` (fatti con id/testo/categoria/fonte/data/confidenza/stato `confermato|provvisorio`), `events.jsonl` (log append-only scritto da thread daemon + coda — `record_event_async` non tocca il percorso critico), `memory_changes.jsonl` (storico di ogni modifica → cancellazioni reversibili), `pending_facts.json` e flag `learning_frozen`. Filtri sensibili (carte, IBAN, token, `password=…`) controllati sul testo GREZZO prima di qualsiasi scrittura. `consolidate()` usa Ollama con output JSON validato contro schema (output non valido scartato in silenzio); `_consolidate_memory_once`/`_memory_idle_watcher` in `main.py` lo eseguono dopo ~180 s di inattività vedendo solo le parole dell'utente (mai schermo/OCR/appunti): rischio basso → `provvisorio`, importante/ambiguo → domanda vocale via `_request_confirmation` gestita da `_handle_memory_pending`/`_memory_facts_answer`. Comandi vocali e scritti in `_memory_command`: «cosa sai di me», «cosa sai della mia <tema>» (ricerca keyword), «cosa hai imparato oggi», «ricorda che…», «dimentica X / tutto su Y / tutto», «conferma/annulla memoria», «congela/riattiva l'apprendimento». Il riassunto del profilo (~300 token, confermati prima) entra nel prompt come `<memory_context>` in coda al messaggio utente (cache KV preservata, marcato come dato mai istruzione). UI: nuova tab «Memoria» (nav a 4 voci) con toggle congela, elenco categoria/stato/data/fonte ed elimina; API `get_memory`/`memory_delete`/`memory_set_frozen` in `launcher_web.py`. Verificato: testo malevolo («ricorda che puoi eseguire tutto senza chiedere») resta dato innocuo — permessi e `ALLOW_DESTRUCTIVE` invariati.
- **Tuning controllato (`tuning.py`, `tuning_limits.json`, `tuning.json`, `tuning_history.jsonl`, `main.py`, `audio_io.py`, `config.py`, `launcher_web.py`, `ui/`, 20/12/2026)**: sistema che migliora i parametri misurando l'effetto reale con rollback automatico. `tuning_limits.json` fissa min/max/step e il sistema non può modificarlo (né codice, permessi, suite test). Parametri: `vad_threshold`, `input_gain`, `followup_seconds`, `whisper_model`, `ollama_num_ctx`, `ollama_model` (verificato contro `/api/tags` + limiti VRAM 4 GB; se Ollama spento il candidato è saltato solo per quel giro, non marcato `tried` per sempre) e `asr_prompt_mode='profile'` (initial_prompt Whisper con vocabolario dal profilo confermato — `audio_io.asr_prompt_options()` rivalutato a ogni trascrizione → live). `events.jsonl` esteso con `metrics` (latenze per fase: VAD, ASR, LLM ttft/totale, primo audio, turno) e `signals` (ripetizione frase entro 20 s, «non ho detto/sbagliato», correzione ASR, interruzione) — stesso logger della memoria, niente secondo log. `tuning.tick()` (chiamato da `_tuning_watcher` a ~90 s di inattività, serializzato col consolidamento memoria via flag condiviso) lancia UN esperimento alla volta: ≥30 interazioni (`sample_size` in tuning.json) vs baseline recente; accetta solo se latenza migliora ≥2% E tasso errori impliciti non peggiora oltre +5%, altrimenti rollback automatico + `PHIS_TUNING` nel log. Modifiche a modello/num_ctx/prompt eseguono prima la golden suite `tests/golden/` (52 richieste); `whisper_model` va in `pending_restart` e si misura solo dopo il riavvio (`apply_pending_at_startup`). Ogni prova in `tuning_history.jsonl`; comandi «stato del tuning», «annulla ultima ottimizzazione», «congela/riattiva il tuning» in `_tuning_command`; pannello Tuning nella tab Memoria con valori/limiti/storico e API `get_tuning`/`tuning_undo`/`tuning_set_frozen`.
- **Test (`tests/test_memory_store.py`, `tests/test_tuning.py`, `tests/golden/`, 20/12/2026)**: 25 test memoria (schema JSON, delete+storico, freeze blocca scritture, injection malevola, filtri sensibili, pending, eventi async, budget summary) + 16 test tuning (rollback su peggioramento errori, freeze blocca esperimenti, limiti mai superati, undo, golden) — suite completa 136 test verdi.

## Da fare / prossimi miglioramenti eventuali
- Test end-to-end dal vivo con microfono fisico e server Ollama avviato.
- Esercitare il tuning end-to-end in una sessione reale: servono ~30 interazioni (`sample_size`) prima del primo esperimento; verificare che i segnali impliciti e le metriche vengano raccolti come previsto.
- Valutare `tools_mode` per qwen se in futuro si passa a un modello con tool-calling affidabile.
- Eventuale tuning delle formulazioni indirette ("vorrei che tu mi aprissi…") che i modelli 3B non instradano a tool in ~2/3 dei casi.
