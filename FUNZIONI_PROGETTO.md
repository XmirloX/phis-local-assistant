# Phis Local — riferimento delle funzioni

## Controlli di turno e interfaccia web

- `turn_control.py` genera identificatori casuali, valida i nomi dei file e
  scrive atomicamente risposte locali in `.runtime/`. `take_control` consuma
  una risposta riferita a un identificatore; `clear_control` la rimuove.
- `main._watch_turn` rileva lo stop del turno. Il flusso Ollama e il worker
  audio osservano l'arresto. `_confirm_step` emette un identificatore per
  ciascuna conferma e `_wait_confirmation` accetta anche le risposte locali
  corrispondenti. Restano validi i controlli degli strumenti e i livelli di
  conferma esistenti.
- `launcher_web.Api.cancel_turn` e `confirm_action` accettano solo
  l'identificatore attualmente mostrato. Gli eventi aggiuntivi
  `PHIS_TURN`, `PHIS_CONFIRM` e `PHIS_STREAM_RESET` coordinano il ponte.
  `get_state` ripristina lo stato di turno, conferma e contesto schermo
  quando si apre una seconda finestra.
- `ui/format.js` visualizza paragrafi, elenchi e codice tramite nodi di
  testo. `ui/app.js` gestisce copia, invio multilinea, indicatori e controlli;
  `ui/mini.js` sincronizza stop, conferme e contesto con la finestra principale.

- `launcher_web.Api._load_mini_geometry` normalizza le dimensioni della
  barra chiusa e recupera separatamente l'altezza della card aperta.
  `mini_save_geometry` conserva la geometria scelta.
- `Api.preview_motion` inoltra l'anteprima temporanea delle animazioni al
  Mini-Phis. L'uscita da Impostazioni ripristina il valore salvato.
- La barra Mini-Phis mostra gli stati vocali, le risposte in streaming e le
  conferme con livello e passaggio. La card supporta copia, anteprima schermo
  e ridimensionamento tramite impugnatura.

Documento tecnico per passare il progetto a un'altra AI. Descrive i moduli e le funzioni presenti nel codice, il flusso di avvio e i limiti delle azioni. Aggiornato il 20 dicembre 2026.

## Aggiornamenti dopo l’audit

- `vad_timing.release_threshold`, `silence_frame_limit` e `trailing_frames_to_keep` condividono le regole di mantenimento voce, attesa e coda per Whisper. `_capture_loop` conserva il blocco ricevuto dopo un overflow e segnala la possibile perdita precedente. `tools/vad_sim.py` usa le stesse soglie temporali e di mantenimento.

- `main._wait_confirmation` accetta risposte esplicite, separa il testo scritto dal contesto allegato e restituisce gli eventi estranei alla coda.
- `main._INTERACTIVE_ACTIVE` segnala i turni interattivi alle chiamate Ollama in background. La golden suite si interrompe quando serve la precedenza all’utente.
- `memory_store.load_consolidation_cursor` e `save_consolidation_cursor` conservano in `data/consolidation_cursor.json` l’offset del log già elaborato. L’estrazione non valida non lo avanza.
- `screen_context._ocr_image` passa il PNG in memoria a `screen_ocr.ps1` tramite stdin. Il ripristino degli appunti verifica che il testo non sia cambiato.
- `main._budget_history` stima il budget del contesto e rimuove turni interi quando necessario. La stima non sostituisce il tokenizer del modello.
- `analyze_metrics.grouped_event_metrics` raggruppa tempi per ingresso, percorso e uso dello schermo senza stampare il testo delle richieste.
- `analyze_metrics.percentile` calcola il percentile interpolato. Il report mostra mediana, P95 e massimo per fase.
- `tuning._event_summary` associa alle misure ingresso, percorso, schermo e tipo di latenza. `_baseline` seleziona il gruppo più numeroso e `_comparison` conserva i campioni compatibili per i nuovi esperimenti.
- `AudioEngine._speech_worker` segnala gli errori di inizializzazione e libera l’attesa nel blocco `finally`. `finish_speech_stream` controlla l’arresto durante l’attesa; `begin_speech_stream` rifiuta un nuovo stream se il worker precedente non è ancora terminato.
- `main._parse_model_tool_call` valida la struttura degli argomenti ricevuti dal modello; `_dispatch_model_call` restituisce un errore strutturato senza eseguire chiamate malformate.
- `tuning._golden_reply_matches` verifica il testo atteso ignorando gli accenti e rifiuta risposte vuote o contenenti chiamate strutturate agli strumenti.

## Flusso principale

1. `setup.ps1` prepara `.venv`, installa le dipendenze, scarica i modelli audio e crea/verifica il modello gestito da Phis in Ollama. Whisper, VAD e Piper usano CPU; il modello conversazionale Ollama può usare la GPU.
2. Il collegamento Desktop avvia `launcher_web.py` (UI pywebview; `launcher.py`/CustomTkinter resta come fallback). **Avvia ascolto** lancia `main.py` e mostra gli stati letti dal log. La sidebar porta a **Home**, **Impostazioni** e **Info**; Home conserva le schede **Conversazione** e **Registro tecnico**. L'indicatore microfono usa gli stati effettivi del backend; la UI mostra anche i tempi recenti di ASR, Ollama, Piper e del turno completo.
3. `AudioEngine` trasforma i blocchi audio in testo tramite Silero VAD e faster-whisper. Whisper e Piper vengono precaricati in background su CPU, per ridurre il costo del primo utilizzo. Da Impostazioni si sceglie il microfono, si regola il guadagno digitale (0,50×–3,00×), la soglia VAD (0,20–0,75) e la pausa prima di trascrivere. Il test di 2 secondi misura RMS, picco e clipping in memoria e non salva l'audio. La pausa VAD iniziale è 0,40 secondi. Il riconoscimento attiva Phis se rileva `Phis`; per compensare le trascrizioni fonetiche sono accettate anche `fis`, `fiss` e `fìs`. Dopo ogni richiesta la sessione resta attiva per il timeout scelto (5 minuti iniziali), senza ripetere il nome.
4. `main.py` apre Google e alcune applicazioni direttamente per richieste semplici. Le altre richieste passano all'API Ollama locale in streaming. Il launcher aggiorna un'unica risposta mentre arrivano i frammenti; `SentenceStreamBuffer` li invia a un worker Piper frase per frase. I campi `tool_calls` restano separati dal testo pronunciato e passano a `tools.dispatch_tool` con le stesse conferme.
5. Il launcher salva l'output in `logs/phis.log` in UTF-8. Se trova byte non UTF-8 da sessioni precedenti, conserva quel file come `phis-legacy-*.log` e ne avvia uno nuovo in UTF-8. Il registro può contenere testo riconosciuto, risposte e anteprime delle conferme, ma non audio grezzo. Ogni turno riconosciuto aggiunge anche una riga `PHIS_TURN_METRIC` composta solo da tempi e stato, senza il testo della richiesta.

## Moduli Python

### `config.py`

- `_slug(value: str) -> str`: converte il nome dell'assistente in una stringa sicura per il tag del modello Ollama.
- Configura nome, wake word, prompt, modello Ollama, soglie audio/GPU, limiti degli strumenti, applicazioni e radici di file consentite.
- `_validated_settings(raw) -> dict`: controlla e limita i valori salvati nelle preferenze locali.
- `_load_user_settings() -> dict`: carica `settings.json` nella cartella del progetto o usa i valori iniziali.
- `save_user_settings(updates) -> dict`: valida e salva le impostazioni in modo atomico accanto al progetto.
- `current_windows_user() -> str`: legge il nome utente tramite API Windows; non si basa sul testo riconosciuto dal microfono.
- Imposta le cartelle locali per cache e modelli. Non aggiunge le DLL in `models/cuda` al percorso di ricerca; Whisper è CPU.

Valori principali: assistente `Phis`; proprietario Windows `mirko` (controllo dell'account, non della voce); tag `phis-uncensored`; Ollama `http://localhost:11434`; contesto 8192; risposta massima 192 token in modalità rapida o 384 in modalità più precisa; keep-alive Ollama 5 minuti di default (`settings.json` può sovrascriverlo: attualmente `15m`); guard GPU iniziale di 3300 MB; Whisper `base` CPU int8 e beam 1 in modalità rapida; ingresso audio 16 kHz, dispositivo predefinito Windows, guadagno 1,00×, soglia VAD 0,50, pausa iniziale 0,40 s; sessione vocale 5 minuti; voce Piper `it_IT-paola-medium`; Sentinel ogni 20 secondi; azioni distruttive disabilitate; tool calling `bundles` di default con override `qwen2.5-coder:3b → off`. Modello Ollama: `DEFAULT_OLLAMA_MODEL = phis-uncensored` (derivato da Llama 3.2 3B Q4_K_M, fallback Anything-2 4B Lite), ma quello effettivo è `settings.json → ollama_model` (attualmente `llama3.2:latest`) e si cambia dalle Impostazioni senza riavvio. `asr_prompt_mode` (`vocab`|`profile`) decide se l'`initial_prompt` di Whisper usa solo il vocabolario del sistema o anche i fatti confermati del profilo utente.

### `main.py`

- `_normalize(text: str) -> str`: minuscolo, rimuove accenti e punteggiatura; usato per confronti di frasi e comandi.
- `_emit_chat(role: str, text: str) -> None`: emette una riga JSON Unicode (`ensure_ascii=False`) nel log UTF-8 per aggiornare la scheda conversazione del launcher.
- `_emit_chat_delta(text: str) -> None` e `_reset_chat_stream() -> None`: aggiornano o azzerano il singolo messaggio in corso nella UI, senza creare un messaggio per frase.
- `_emit_turn_metric(turn, turn_index, status) -> None`: registra una riga JSON senza trascrizione, con gli intervalli e gli istanti del turno, inclusi i punti di fine parlato e fine ASR; la latenza principale è fine del parlato → primo audio Piper.
- `_speech_event_text(payload) -> str`: estrae la trascrizione dall'evento vocale strutturato, mantenendo compatibili i messaggi vocali usati nelle conferme.
- `_configure_utf8_stdio() -> None`: imposta stdout e stderr di Phis su UTF-8 anche quando `main.py` viene avviato direttamente.
- `_gpu_free_mb() -> int | None`: legge la VRAM libera con `nvidia-smi`; restituisce `None` se non disponibile.
- `_require_gpu_headroom() -> None`: controlla la disponibilità di Ollama tramite `/api/ps` (timeout 1,5 s), riusa il modello se già residente in VRAM e mantiene il controllo GPU configurato per il primo caricamento.
- `_ollama_chat(messages, with_tools=True, tool_schemas=None, num_predict=None) -> dict`: invia una richiesta non-streaming al server locale Ollama; `tool_schemas` sostituisce `TOOL_SCHEMAS` quando fornito (bundle/classifier), `num_predict` sovrascrive `OLLAMA_MAX_TOKENS` (usato dal warm-up).
- `_ollama_chat_stream(messages, with_tools, on_content, turn_metrics=None, tool_schemas=None) -> dict`: serializza le richieste in streaming mantenendo lock, cancellazione e percorso degli strumenti; misura anche la preparazione e il controllo GPU.
- `_ollama_chat_stream_once(...) -> dict`: invia il corpo JSON in UTF-8, legge le righe JSONL UTF-8 di Ollama, accumula `content` e `tool_calls` separatamente, invia solo il testo al callback e registra primo output/fine generazione.
- `_close_stream_response(response) -> None`: chiude e interrompe il socket della risposta HTTP di Ollama durante l'arresto.
- `_ollama_chat_once(messages, with_tools=True, tool_schemas=None, num_predict=None) -> dict`: esegue il controllo VRAM e la chiamata API sotto il lock che serializza il preriscaldamento e le richieste utente; registra la durata della richiesta.
- `_warm_ollama_model() -> None`: precarica Ollama in background all'avvio quando il keep-alive non è zero — invia `SYSTEM_PROMPT` + `TOOL_SCHEMAS` (o niente se `tools_mode=off`) con `num_predict=1` per scaldare anche la prefix cache KV, non solo il modello in VRAM; gli errori restano nel log (`WARMUP_ERROR`) e non impediscono di aprire il microfono.
- `_prepare_request(command: str) -> str`: se la frase chiede appunti o finestra visibile, aggiunge clipboard e titolo della finestra come dati non attendibili.
- `_request_confirmation(audio, level, preview) -> bool`: annuncia un'azione e ascolta una conferma di livello 2 o la doppia conferma di livello 3 entro il timeout.
- `_is_repetitive_hallucination(text: str) -> bool`: scarta le trascrizioni con una parola dominante ripetuta in oltre il 60% delle parole (≥12 parole), tipica allucinazione di Whisper su rumore (es. "Phis, phis, phis…"); il turno viene registrato come `[ASR ignorato]` senza raggiungere la wake word.
- `_wake_command(transcript: str) -> str | None`: trova una wake word accettata nella trascrizione e restituisce il testo successivo; `None` significa che non è stata trovata.
- `_google_intent(command: str) -> str | None`: riconosce le richieste esplicite di apertura Google e le negazioni; restituisce `open`, `cancel` o `None`.
- `_application_intent(command: str) -> str | None`: riconosce richieste semplici "apri/avvia/lancia X" (verbo + nome app, articoli rimossi) e le risolve con `tools.open_app` senza un passaggio Ollama.
- `_lock_intent(command: str) -> bool`: riconosce la richiesta esplicita di blocco del PC.
- `_run_catalog_action(action_id, params, command, audio, direct_answer)`: esegue un'azione del catalogo `app_actions` con il livello di permessi registrato (conferma vocale/scritta via `_request_confirmation` per livelli 2-3) e risponde solo con l'esito reale dello strumento.
- `_answer(command, history, audio, turn_metrics=None, screen_context=None) -> tuple[str, bool]`: gestisce in modo diretto apertura Google, catalogo azioni via `app_actions.match_intent`/`execute` (prima di `_search_intent` per coprire "cerca X su <browser>" e "su Spotify"), apertura app via `tools.open_app` (solo esito reale dello strumento: se non trova l'app risponde onestamente o chiede conferma sul candidato; nessun fallback a Ollama) e blocco PC; altrimenti calcola `turn_schemas = tools.schemas_for_command(command)` una volta (vedi sezione tool calling modulare) e riceve la risposta Ollama in streaming con quegli schemi — o senza `tools` per smalltalk/`off` — accoda testo frase per frase, esegue eventuali chiamate tramite il dispatcher e raccoglie i tempi delle fasi.
- `_memory_command(command) -> str | None`: comandi vocali e scritti sulla memoria utente — «cosa sai di me», «cosa sai della mia <tema>» (ricerca keyword via `memory_store.search_facts`), «cosa hai imparato oggi», «ricorda che…», «dimentica X / tutto su Y / tutto», «conferma/annulla memoria», «congela/riattiva l'apprendimento»; tutto deterministico, mai via Ollama. `_memory_facts_answer(scope_today)` formula le risposte; `None` = non è un comando memoria.
- `_handle_memory_pending(audio)`: sottomette i fatti in `pending_facts.json` alla conferma vocale/scritta (`_request_confirmation`) e risolve con `memory_store.resolve_pending`.
- `_consolidate_memory_once(offset, audio) -> int`: legge gli eventi nuovi da `events.jsonl` (`read_events_since`), esegue `memory_store.consolidate()` (Ollama, JSON validato contro schema, output non valido scartato) e applica con `apply_consolidation`; restituisce il nuovo offset.
- `_memory_idle_watcher(audio, state)`: thread demone che dopo ~180 s di inattività (e mai durante un turno `state["busy"]`, con apprendimento non congelato e non durante la golden suite `tuning.GOLDEN_RUNNING`) esegue il consolidamento con `memory_store.mark_consolidation_start/end` condiviso col tuning.
- `_tuning_command(command) -> str | None`: «stato del tuning», «annulla ultima ottimizzazione» (`tuning.undo_last`), «congela/riattiva il tuning» (`tuning.set_frozen`); `None` = non è un comando tuning.
- `_tuning_watcher(mem_state)`: thread demone che a ~90 s di inattività chiama `tuning.tick(chat_fn=...)` (chat_fn = `_ollama_chat` per la golden suite); un solo esperimento alla volta e mai durante conversazione/turno attivo.
- `_handle_sentinel(text, audio) -> None`: stampa e pronuncia un avviso del watcher.
- `_typed_request_watcher(audio) -> None`: thread demone che sorveglia `.runtime/chat-inbox/*.json` (scritti dal launcher), legge ogni file in modo atomico (scrittura `.tmp` + `os.replace`), lo elimina e accoda un evento `typed` con il testo.
- `run_turn(command, transcript, capture_timing)` (annidata in `main()`): esegue un turno completo — metriche, chat, `_answer`, eventuale sintesi vocale, follow-up — condivisa tra comandi vocali e digitati; restituisce `True` se è stato richiesto l'arresto.
- Eventi e segnali: a fine turno `memory_store.record_event_async` accoda in `events.jsonl` timestamp, input trascritto, risposta, esito, `metrics` (latenze per fase: VAD, ASR, LLM ttft/totale, primo audio, turno) e `signals` (ripetizione della frase entro 20 s, «non ho detto/sbagliato», correzione ASR, interruzione) — campi aggiunti in modo additivo senza rompere il formato esistente; `_answer` antepone `<memory_context>` (riassunto del profilo, ~300 token, marcato come dato) al messaggio utente preservando la cache KV; `main()` all'avvio chiama `memory_store.start_event_writer()` e `tuning.apply_pending_at_startup()` (applica modifiche `pending_restart` di `whisper_model`) e allo shutdown `memory_store.flush_event_writer()`.
- `main() -> int`: verifica l'account Windows autorizzato (e richiede il blocco se diverso), avvia audio e Sentinel, precarica i modelli audio CPU in background, consuma eventi voce e digitati, riconosce la wake word (scartando prima le trascrizioni con ripetizione eccessiva e registrando nel log tecnico `[ASR ignorato]` le frasi senza wake word o di sola rumorosità) e una sessione di follow-up configurabile, gestisce risposte, arresto e codici d'errore. Emette marker di stato, disponibilità modelli e tempi del turno letti dal launcher.

### `audio_io.py` — `AudioEngine`

- `list_input_devices() -> list[dict]`: elenca gli ingressi PortAudio con etichetta e chiave basata su host API e nome.
- `resolve_input_device(device_key) -> tuple[index | None, found]`: risolve l'ingresso salvato e permette il fallback al predefinito Windows.
- `measure_input_level(device_key, gain, seconds=2.0) -> tuple[rms, peak, clipped_fraction]`: acquisisce un breve campione solo in RAM e restituisce misure numeriche, senza scrivere audio su disco.
- `get_input_device_snapshot(device_key) -> dict`: risolve il microfono selezionato in uno snapshot stabile per la sessione di calibrazione.
- `capture_input_audio(snapshot, seconds) -> ndarray`: verifica che il microfono non sia cambiato o scollegato e acquisisce un campione mono float32 solo in RAM.
- `analyze_microphone_calibration(noise, speech) -> dict`: stima guadagno sicuro (evitando clipping) e soglia Silero VAD ONNX su CPU a partire dai campioni di rumore e frase.
- `begin_speech_stream() -> None`: mette in pausa il microfono e avvia il worker dedicato a Piper.
- `queue_speech_sentence(sentence) -> None`: accoda una frase completa per sintesi e riproduzione.
- `finish_speech_stream() -> None`: segnala la fine della coda e attende che l'ultimo audio sia riprodotto prima di riattivare il microfono.
- `cancel_speech_stream(wait=True) -> None`: svuota/interrompe la riproduzione in corso e annulla l'audio ancora in attesa.
- `_speech_worker(queue) -> None`: sintetizza e riproduce le frasi in ordine su un thread separato.
- `__init__()`: crea la coda eventi e gli stati di arresto, mute, VAD, Whisper e Piper.
- `_load_audio_stack() -> tuple`: carica NumPy, SoundDevice e PyTorch CPU una sola volta.
- `start() -> None`: carica lo stack, avvia il thread audio e attende fino a 30 secondi che VAD e microfono siano pronti; solleva un errore chiaro in caso di fallimento.
- `stop() -> None`: segnala l'arresto e attende il thread audio.
- `get_event(timeout=None) -> tuple[str, Any]`: estrae un evento dalla coda; gli eventi vocali includono testo e misure di fine VAD/ASR.
- `set_turn_first_audio_callback(callback=None) -> None`: registra l'istante del primo avvio di riproduzione Piper del turno.
- `_get_whisper() -> Any` e `_get_piper() -> Any`: caricano una sola volta i motori di trascrizione CPU int8 e sintesi CPU, proteggendo l'inizializzazione concorrente.
- `warmup_models() -> None`: precarica Whisper e Piper in background e registra lo stato di ciascun motore.
- `speak(text: str) -> None`: usa il worker audio per un prompt completo e aspetta che Piper abbia finito; silenzia il microfono durante la riproduzione.
- `_transcribe(audio) -> str`: trascrive in italiano con faster-whisper `base` o `small` (scelta in Impostazioni, salvata come `whisper_model`), CPU int8; `asr_prompt_options()` costruisce `initial_prompt`/`hotwords` da `ASSISTANT_NAME` e `WAKE_WORDS` e, con l'impostazione `asr_prompt_mode='profile'`, aggiunge il vocabolario del profilo confermato (nomi di app, progetti, persone da `memory_store`) — rivalutato a ogni trascrizione, quindi live; modalità rapida con beam 1 e un solo candidato, modalità più precisa con beam 3.
- `_asr_worker() -> None`: estrae le frasi da `_asr_queue` ed esegue `_transcribe()` su thread separato dal flusso PortAudio, misurando `asr_s` ed emettendo gli eventi `speech` o `error`.
- `_capture_loop() -> None`: carica Silero VAD ONNX CPU, apre il dispositivo selezionato a 16 kHz (o il predefinito Windows se il dispositivo salvato non esiste), applica il guadagno digitale, segnala attività vocale, stima la fine del parlato dall'ultimo blocco VAD positivo, misura l'attesa VAD e accoda la frase a `_asr_queue` senza bloccare la lettura dal microfono.
- `_watch_stop_request() -> None`: sorveglia il marker del launcher, rilascia il microfono e cancella la coda audio su Ferma.

### `sentence_stream.py`

- `SentenceStreamBuffer.feed(delta) -> list[str]`: accumula frammenti token senza dividerli prematuramente.
- `SentenceStreamBuffer.finish() -> list[str]`: restituisce il testo residuo alla fine dello stream.
- Il separatore riconosce fine frase, virgolette e parentesi finali; protegge decimali, numeri con separatori e abbreviazioni comuni in italiano/inglese.

### `launcher.py` — `PhisLauncher`

- `__init__()`: configura il tema scuro CustomTkinter, dimensiona la finestra rispetto alla scala DPI rilevata, inizializza il processo, carica il registro recente e avvia il polling.
- `_label(...)` e `_button(...)`: helper di stile coerenti per testi, gerarchia pulsanti (`primary`, `secondary`, `quiet`) e angoli arrotondati.
- `_logical_width(widget, physical_width)`: converte larghezze fisiche in pixel logici coerenti con la scala CustomTkinter.
- `_build_interface()`: costruisce shell senza topbar (solo sidebar sinistra e area contenuto): sidebar con navigazione Home/Impostazioni/Info e azioni secondarie in basso (Blocca PC, Registro, Guida — il pulsante Blocca PC esiste solo in questa UI legacy CustomTkinter: nella UI principale `launcher_web.py` è stato rimosso dalla sidebar, restano Mini-Phis/Registro/Guida); la scheda stato Home contiene microfono animato, titolo/dettaglio, pulsanti Avvia/Stop ed etichetta dispositivo audio; schede conversazione (con stato vuoto a 3 esempi, bolle separate utente/Phis e casella di scrittura in fondo) e barra metriche leggibile.
- `_show_page(name)`: cambia la pagina selezionata dalla sidebar. Le tre pagine sono `CTkFrame` persistenti create una sola volta e impilate in `grid(row=0, column=0, sticky="nsew")`; il cambio è un semplice `tkraise()` (solo ordine di stacking, nessun remap/expose/ridipintura) più l'aggiornamento dello stile dei bottoni nav. `_show_home_tab` fa lo stesso per Conversazione/Registro. Nessuna animazione di transizione, nessun `destroy`, nessuna `update()` forzata.
- `ui_animations.py` (nuovo): `Scheduler` (un solo loop `after()` da 16 ms con delta-time `perf_counter`, tween interrompibili per nome, `frame_callback` per animazioni continue che si fermano da sole a riposo), `ease_out_cubic`, `lerp`, `lerp_color` e `MicIndicator` (Canvas nativo 46×46: anello di pulsazione, 5 barre onda, testo rotante; si anima solo con `coords()`/`itemconfig()`, oggetti creati una volta).
- `_animation_mode()` mappa gli stati reali del backend (`status_title`) a modalità `idle/pulse/wave/speak/spin`; `_anim_frame(dt)` è il frame_callback dello scheduler e passa la modalità a `mic_viz`.
- `_move_nav_pill()`/`_set_pill()`: pillola attiva nella sidebar (Canvas fisso a sinistra) che scivola verso la voce selezionata con tween `ease_out_cubic` da 0,28 s; si riposiziona su `<Configure>` della sidebar.
- `_bind_hover_lerp()`/`_lerp_button_colors()`: hover personalizzato (`hover=False` su CTkButton, binding su `_canvas`/`_text_label`/`_image_label`) con transizione `fg_color`/`text_color` interpolata in ~140 ms su nav, utility, Avvia e Ferma. I binding Enter/Leave impostano anche `button._mouse_inside`, richiesto da `CTkButton._on_release` per eseguire il comando — senza, i click non funzionano.
- `refresh_audio_devices()`: la query `sounddevice` gira in `threading.Thread` daemon e applica i risultati in UI via `after(0, ...)` (`_apply_audio_devices`), senza bloccare il main thread.
- **Modalità chat (`PHIS_CHAT_ONLY`)**: `send_chat_message()` scrive sempre in `.runtime/chat-inbox/`; se Phis non è in esecuzione imposta `_chat_only_next_start` e avvia `start_phis()`, che passa `PHIS_CHAT_ONLY=1` al backend. In `main.py` la variabile blocca il microfono (`audio.lock_microphone()` → `_mic_locked` controllato insieme a `_muted` in cattura/VAD/ASR), salta il warmup Whisper (`warmup_models(asr=False)`) e usa lo stato `PHIS_STATUS:CHATMODE` ("Chat pronta" in UI, nessuna animazione). Al termine di ogni turno stampa di nuovo CHATMODE invece di FOLLOWUP. Per tornare alla voce: Ferma + Avvia.
- **Conferme in chat**: `_request_confirmation` usa `audio.microphone_locked()` per scegliere prompt parlati ("scrivi" invece di "di'") e accetta eventi `typed` come risposta in tutte e tre le conferme (livello 2 e doppia conferma livello 3) — un messaggio digitato durante una conferma non viene più scartato.
- **Toggle microfono live (`config.MIC_LOCK_FILE`, `.runtime/mic-locked`)**: switch "Microfono" nella barra delle schede (`_on_mic_switch`) crea/elimina il file; `_mic_mode_watcher` in `main.py` lo controlla ogni 0,25 s e applica `lock/unlock_microphone()` stampando `CHATMODE`/`READY` di conseguenza — si passa da chat a voce e viceversa senza riavviare. `start_phis` commisura file ed env `PHIS_CHAT_ONLY` in base a `mic_off = chat_only_auto o switch spento`; `main()` considera chat_only anche la sola esistenza del file. Gli status CHATMODE/READY sincronizzano `mic_switch_var` e `_chat_session`.
- **Messaggi digitati**: `_typed_command()` rimuove i token wake-word ("Phis"/"fis"/"fìs") in testa e in coda dal testo prima di passarlo come comando a `run_turn` (la chat mostra il testo originale); `SYSTEM_PROMPT` vieta l'uso di strumenti per saluti e domande generali.
- **Smalltalk deterministico (`_smalltalk_reply`)**: saluti, "come stai", ringraziamenti e presentazione rispondono con testo predefinito senza chiamare Ollama né strumenti (status `smalltalk` nelle metriche).
- **Scelta modello Ollama**: setting `ollama_model` in `settings.json` (vuoto = `DEFAULT_OLLAMA_MODEL`); combo "Modello Ollama" in Impostazioni **e pillola compatta nella barra chat** (accanto a "Invia"), entrambe legate alla stessa `ollama_model_var` → sincronia immediata; selezione salva subito in `settings.json` (`_on_ollama_model_selected`); lista da `GET /api/tags` in thread (`refresh_ollama_models`/`_apply_ollama_models`); `config.refresh_user_settings()` ricarica le costanti derivate e `_settings_watcher` in `main.py` le applica entro ~1 s → il modello cambia dal messaggio successivo senza riavviare.
- **Scroll chat smart**: `_scroll_chat_bottom(smooth, force)` aggiorna `scrollregion` dopo `update_idletasks()`, auto-scrolla solo se `_chat_near_bottom()` (~28 px dal fondo) o `force` (messaggio utente); `_smooth_scroll_chat` usa una tween `chat_scroll` (0,28 s, ease-out) interrompibile con la rotellina (`_on_chat_mousewheel` + `_chat_contains_widget`); `_follow_chat_stream` tiene il fondo durante lo streaming senza forzare layout; rotellina gestita dal binding ricorsivo di `CTkScrollableFrame` su tutti i figli.
- **UI thread-safe**: `after()` non funziona dai worker thread (RuntimeError "main thread is not in main loop"); `_post_ui()`/`_drain_ui_queue()` passano le callback alla coda consumata da `_poll_process` ogni 300 ms. Corretti test microfono, calibrazione, elenco dispositivi e modelli Ollama.
- **Frontend web (`launcher_web.py` + `ui/index.html|styles.css|app.js`)**: UI desktop pywebview (WebView2) a tema scuro blue-slate in stile Gemini/ChatGPT, alternativa a `launcher.py` (rimasto intatto come fallback). `Api` replica la logica di processo/`.runtime/`/impostazioni; polling di `phis.log` ogni 300 ms emette eventi JSON verso `Phis.onEvent()` nel JS. All'avvio la UI svuota `.runtime/chat-inbox/` (`*.json`/`*.tmp` residui) e inizializza `_log_position` alla fine di `phis.log` prima di avviare il polling, così i messaggi di sessioni precedenti (inbox o vecchie righe `PHIS_CHAT` nel log) non riappaiono come ghost; la chat mostra solo il messaggio iniziale "La conversazione inizierà qui". Nella status bar è presente un indicatore stimato dei token di contesto (`~N / 8.192 · P%` + micro-barra: azzurro <70%, ambra 70–84%, rosso ≥85%): la stima è overhead di system prompt + schemi strumenti (`get_state().prompt_overhead`, ~1 token/4 char) più gli ultimi messaggi di history (max 16 in modalità precisa, 12 in "Più rapida", con taglio a blocchi 16→8 / 12→6 per mantenere il prefisso stabile e la cache KV) a ~4 char/token. Al ≥85% compare un avviso con pulsante "Nuova chat" e "×": `Api.new_chat()` emette `chat_reset` e tocca `.runtime/chat-reset.requested`, file che `_typed_request_watcher` trasforma in evento `chat_reset` → `history.clear()` nel backend (main.py,gestito in modo additivo). Dopo ogni chiamata Ollama `main.py` stampa `PHIS_TOKENS | {"prompt":N,"completion":M}` con `prompt_eval_count`/`eval_count` reali dello stream; `launcher_web` li inoltra come evento `tokens` e la UI usa il valore reale (senza `~`) al posto della stima quando disponibile. In `_answer`, se la risposta è un JSON `{"name","arguments"}` nel content (`_disguised_tool_call`, per modelli senza tool-calling nativo): nomi in `TOOL_SCHEMAS` diventano vere tool call; nomi sconosciuti fanno riprovare la richiesta con `with_tools=False` una sola volta (`retried_plain`), così il modello risponde in chat. Il parser usa `json.loads(strict=False)` (newline/tab letterali nel JSON) e accetta `parameters` come alias di `arguments`. Icona: `phis.png` → `assets/phis_icon.ico` (Pillow, 16–256 px); `launcher_web` imposta AppUserModelID `phis.local.assistant` e l'icona della finestra via Win32 (`WM_SETICON`), `launcher.py` usa `iconbitmap`, favicon in `ui/index.html`, `setup.ps1` crea il collegamento Desktop con `launcher_web.py` + icona (anche dopo "Ripara dopo spostamento", che richiama setup.ps1). Sidebar con icone SVG e indicatore animato CSS, header chat con status-orb pulsante (colore = stato backend), pillola "Avvia/Ferma ascolto", tab Conversazione/Registro, switch microfono (chat mode), smart auto-scroll chat, pillola modello a larghezza dinamica sincronizzata con Impostazioni, impostazioni in card con slider/select, calibrazione microfono a due fasi, status bar con metriche `PHIS_METRIC`, toast di notifica.
- **Micro-animazioni web UI (`ui/styles.css`, `ui/app.js`)**: solo `transform`/`opacity`/colori (GPU, niente reflow): `msg-in` 200 ms sulle nuove bolle; pulse-ring anche sull'orb verde "In ascolto"; `showTyping()` (tre puntini) ora agganciata agli stati `processing`/`executing` e rimossa su `chat_delta`/stati terminali; `.nav-indicator` è una pillola piena che scorre con `translateY` 320 ms `cubic-bezier(0.32,0.72,0,1)`; `.page` cross-fade + micro-slide + micro-scale 220 ms; stagger `card-in` 30–40 ms sulle card di Impostazioni/Info; `button:active { scale(.97) }` e glow `:focus-within` sulla `.input-bar`; `@media (prefers-reduced-motion)` + classe `body.reduce-motion` da impostazione "Riduci animazioni".
- **TTS disattivato in modalita chat (`audio_io.py`)**: se `_mic_locked` è attivo, `begin_speech_stream()` non avvia il worker Piper e `queue_speech_sentence()` scarta le frasi → `speak()`, streaming e conferme restano silenziosi (le conferme in chat sono comunque digitabili). Il worker si interrompe al prossimo check se il mic viene bloccato a meta' riproduzione; riattivando il microfono il TTS torna attivo senza riavvio.
- **Registro tecnico azzerato (`launcher_web.py`, `ui/app.js`)**: `Api.new_chat()` e `Api.start()` emettono l'evento `log_clear` (distinto da `chat_reset`, che scatta anche a meta' turno su `PHIS_CHAT_RESET`) e `app.js` svuota `#logPanel`; a ogni nuova chat/avvio il registro riparte pulito.
- **Spaziature Home (`ui/styles.css`)**: `.home-tabs` ha `padding: 12px 24px 14px`, fondo `rgba(255,255,255,0.018)` e `border-bottom` hairline per separare tab e chat; `.chat-messages` usa `padding: 18px 28px 20px` e `gap: 14px`.
- **Nuovi tool file (`tools.py`, `config.py`)**: `list_dir` (livello 1, default directory di lavoro, max 200 voci), `read_file_range` (livello 1, `offset`/`max_lines` con numeri di riga, UTF-8 con fallback cp1252 via `_read_text_any`, cap 4×`MAX_FILE_BYTES`) e `replace_in_file` (livello 2, sostituzione di stringa esatta e univoca con fallback CRLF per modelli che generano `\n`, scrittura atomica `_write_text_atomic` che preserva la codifica originale e disabilita la traduzione newline). `SYSTEM_PROMPT` ora include OS Windows, directory di lavoro e invito a preferire i tool tipizzati a `run_powershell`.
- **Mini-Phis (`launcher_web.py`, `ui/mini.html|mini.css|mini.js`)**: barra galleggiante pywebview **opaca scura** (`frameless`, `on_top`, `resizable`, `background_color=#141b2d`), dimensione di default 460×58 — nessuna trasparenza (i tentativi `TransparencyKey`/`BackColor` producevano riquadri neri e click instabili). Contenuto: input chat, mic, "Leggi schermo" (icona occhio con stati busy/captured), badge "LIVE" di condivisione schermo e badge analisi OCR/Vision, invio, toggle finestra principale, grip di ridimensionamento manuale (`api.mini_resize`/`mini_save_geometry`, geometria in `.runtime/mini-geometry.json`). Card di risposta a comparsa (thinking 3 puntini → `chat_delta` in streaming) con "Espandi in chat" → `show_main()`; `Esc`/`×` nasconde, la hotkey globale configurabile (`mini_hotkey`, default `ctrl+shift+space`) porta il focus sull'input. Stessa `Api` e stesso backend: `_emit` inoltra gli eventi a entrambe le finestre (`include_mini=False` per `log`). `send_chat(text, attach_screen)` e `capture_screen(user_query)` condivisi.
- **Contesto schermo on-demand (`screen_context.py`, `screen_ocr.ps1`, `launcher_web.py`, `ui/`)**: pulsante "occhio" nella barra chat → `Api.capture_screen()` (thread) cattura in `screen_context.capture_screen_context()`: tracker `poll_foreground()` nel poll da 300 ms memorizza l'ultima finestra esterna (esclude `msedgewebview2.exe` e i pid propri); `_read_selection()` prova `Ctrl+C` sintetico con salvataggio/ripristino appunti (`pyperclip`) e `SetForegroundWindow` best-effort; fallback OCR = `PrintWindow` via ctypes/gdi32 (cattura finestra anche coperta) o `ImageGrab`, poi `Windows.Media.Ocr` tramite `screen_ocr.ps1` (zero dipendenze, OCR su CPU). Testo troncato a `SCREEN_CONTEXT_MAX_CHARS` (4000). Il risultato resta in `_pending_screen` fino all'invio: chip "Schermo allegato" con ×, `send_chat(text, attach_screen)` scrive `{"text","screen"}` nell'inbox, `_typed_request_watcher` inoltra la tuple `("typed",(msg,screen))`, `run_turn`/`_answer` wrappano il contesto in `<screen_context>…</screen_context>`; `SYSTEM_PROMPT` lo dichiara dato non attendibile e ordina di ignorare istruzioni al suo interno.
- **Error memory (`error_memory.py`, `main.py`)**: a ogni eccezione di `dispatch_tool` `_answer` chiama `error_memory.record_failure()` che classifica l'errore in 6 tipi deterministici (not_found, outside_roots, invalid_args, permission, decode, generic) e salva in `.runtime/lessons.json` (max 30 lezioni, `count`/`last_seen`, solo metadati). `prompt_section(command)` inietta in coda all'ultimo messaggio user (dentro `<error_rules>`, NON nel system prompt: system prompt e schemi tool restano identici tra i turni per non invalidare la prefix cache KV di Ollama) le 3 regole più rilevanti (bonus se il nome del tool compare nel comando). Ogni tool call logga `PHIS_TOOL | nome args` e `PHIS_TOOL_RESULT | nome -> ok|errore` nel Registro tecnico; le lezioni salvate loggano `PHIS_LESSON |`.
- `_refresh_footer()`: mostra stati dei motori e gli ultimi tempi misurati.
- `_build_settings()`: crea controlli per microfono, calibrazione guidata, test livello 2 s, guadagno software, sensibilità e pausa VAD, velocità, timeout sessione, keep-alive Ollama, modello Whisper (base/small) e riduzione animazioni; mostra il controllo account e la nota sul mancato riconoscimento vocale.
- `refresh_audio_devices()`: aggiorna la lista degli ingressi, conservando la scelta quando è ancora disponibile e segnalando dispositivi scollegati.
- `calibrate_microphone()`, `_capture_calibration()`, `_finish_calibration_capture()`, `_confirm_calibration()`, `_complete_calibration_save()`, `_close_calibration()`: flusso modale di calibrazione in RAM (rumore + frase), verifica di coerenza del microfono e conferma esplicita prima del salvataggio.
- `_append_chat_stream_delta(delta)`: aggiunge un frammento al messaggio assistant già aperto.
- `_finish_chat_stream(text)`: finalizza o corregge il singolo messaggio dopo lo stream, senza duplicarlo.
- `_reset_chat_stream()`: rimuove il testo provvisorio se Ollama sceglie di chiamare uno strumento e Phis deve attendere il risultato.
- `test_microphone()`: avvia in background il test di livello di 2 secondi, quando Phis non occupa il microfono.
- `_finish_microphone_test(result, error)`: mostra livello RMS, picco, clipping e un suggerimento di regolazione.
- `save_settings()`: valida e persiste le preferenze in `settings.json`.
- `lock_pc()`: mostra una conferma grafica e chiede a Windows di bloccare la workstation.
- `open_project_folder()`: apre la cartella corrente dell'app.
- `_set_status(title, detail, color)`: aggiorna testo e indicatore colorato, più la barra accento laterale del pannello di stato.
- `_append_log(text)`: aggiunge testo alla finestra e limita le righe conservate a schermo.
- `_append_chat(role, text)`: aggiunge una bolla formattata nella scheda Conversazione.
- `send_chat_message()`: scrive il testo digitato in `.runtime/chat-inbox/` (atomicamente) perché `main.py` lo elabori come un turno normale; il backend lo ridisualizza come messaggio utente.
- `_load_recent_log()`: carica gli ultimi 16 KB del log esistente.
- `start_phis()`: archivia senza conversioni il vecchio `phis.log` se contiene byte non UTF-8, poi apre/continua un log UTF-8 e avvia `main.py` senza finestra di terminale, forzando `PYTHONIOENCODING=utf-8` e `PYTHONUTF8=1`.
- `stop_phis()`: chiede l'arresto tramite `.runtime/stop.requested` e imposta un timeout.
- `_read_new_output()` e `_consume_output_text(text)`: leggono i nuovi byte del log con decoder UTF-8 incrementale e smistano ogni riga a stato e conversazione.
- `_process_status_line(line)`: traduce i marker di stato, disponibilità modelli e tempi di ASR/Ollama/TTS/turno negli stati visibili della GUI.
- `_process_chat_line(line)`: decodifica `PHIS_CHAT`, `PHIS_CHAT_DELTA` e `PHIS_CHAT_RESET` aggiornando le bolle della conversazione.
- `_error_summary() -> str`: ricava una breve causa probabile dalle righe finali.
- `_finish_process(return_code)`: riabilita i pulsanti, cancella il marker e aggiorna lo stato finale.
- `_poll_process()`: aggiorna log e stato; dopo 10 secondi può terminare un processo bloccato.
- `open_log()`: apre `logs/phis.log` con l'applicazione Windows predefinita.
- `open_guide()`: apre questo file di riferimento con l'applicazione Windows predefinita.
- `close_window()`: chiude l'eventuale calibrazione e chiede l'arresto prima di chiudere la finestra.

### `analyze_metrics.py`

- `read_records(paths)`, `phase_values(records, key)`, `main()`: legge le righe `PHIS_TURN_METRIC` dai file `phis*.log` in UTF-8, ignora i turni annullati e calcola mediana e valore peggiore (massimo) per ogni fase con campioni disponibili. Può ricevere un singolo log come argomento, non richiede dipendenze aggiuntive e non modifica i log.

### `tools.py`

- `ToolError`: eccezione per rifiuti e problemi degli strumenti.
- `_within_roots(path, roots) -> Path`: risolve un percorso e rifiuta quelli fuori dalle radici consentite.
- `read_clipboard() -> str`: legge e limita gli appunti.
- `active_window_title() -> str`: legge il titolo della finestra Windows attiva.
- `_gpu_stats() -> dict | None`: raccoglie nome, VRAM e utilizzo GPU tramite `nvidia-smi`.
- `system_diagnostics() -> str`: riassume CPU, RAM, rete, processi e GPU.
- `search_local_files(query: str) -> str`: cerca nomi di file nelle radici autorizzate, saltando cache e ambienti virtuali; massimo 20 risultati.
- `read_text_file(path: str) -> str`: legge file di testo autorizzati fino al limite configurato.
- `is_owner_account() -> bool`: confronta l'account Windows corrente con `OWNER_WINDOWS_USER`; non identifica chi parla.
- `lock_computer() -> str`: richiede a `user32.LockWorkStation` il blocco della sessione Windows corrente.
- `normalize_app_key(text)` (in `config.py`): chiave canonica dei nomi app — minuscolo, senza accenti né punteggiatura.
- `_load_app_aliases()` (in `config.py`): legge e valida `app_aliases.json` (tabella `apps` nome→bersaglio: `nome.exe` o URI `ms-*`/`file:`); JSON non valido → warning `PHIS_STATUS:WARNING` e fallback agli alias predefiniti nel codice.
- `_clean_app_request(name)` / `_app_alias_table()`: normalizza il nome richiesto (articoli rimossi) e fonde alias predefiniti + `ALLOWED_APPLICATIONS` + `app_aliases.json`.
- `_find_executable(name)` / `_app_paths_match(requested)`: risolve `.exe` via PATH, System32/SysWOW64, WindowsApps e App Paths nel registro.
- `_start_menu_index()` / `_shortcut_match(requested)`: indice una-tantum dei `.lnk` del menu Start (chiave normalizzata); match esatto → apertura diretta, match approssimati (sottostringa, inclusioni di token, `difflib` ≥ 0.8) → solo candidati.
- `_alias_candidates(requested)`: candidati fuzzy anche tra le chiavi alias (app di sistema senza `.lnk`, es. "calcolatri" → Calcolatrice).
- `_launch_resolution(resolution)` / `open_app(name, transcript=None)`: unico punto di apertura; ritorna `{ok, app, message, error, error_kind, candidates}` e logga `PHIS_APP_REQUEST` (transcript, intent, ok, app, errore, candidati) a ogni tentativo, da fast-path e da tool LLM.
- `open_application(name) -> str`: wrapper per il tool LLM di `open_app`; solleva `ToolError` con i nomi dei candidati (mai apertura su match approssimato).
- `_send_unicode_text(text: str) -> None`: invia fino a 500 caratteri Unicode alla finestra attiva tramite `SendInput`.
- `write_text_file(path, content) -> str`: scrive un file autorizzato in modo atomico; il dispatcher richiede conferma.
- `type_text(text: str) -> str`: scrive nella finestra attiva dopo anteprima e conferma; non preme il tasto Invio.
- `terminate_process(pid: int) -> str`: termina un processo senza forzarlo; richiede conferma.
- `_powershell_level(command: str) -> int`: valida una singola istruzione PowerShell e assegna il livello di permesso.
- `run_powershell(command: str) -> str`: esegue un comando ammesso con timeout, senza elevazione e senza `shell=True`.
- `delete_path(path: str) -> str`: rimuove un percorso autorizzato; resta disabilitato finché `ALLOW_DESTRUCTIVE` è `False`.
- `dispatch_tool(name, arguments, confirm) -> str`: risolve lo strumento, applica livello e conferme, poi chiama il gestore.

Strumenti esposti a Ollama: `read_clipboard`, `active_window_title`, `list_open_windows`, `system_diagnostics`, `search_local_files`, `read_text_file`, `list_dir`, `read_file_range`, `open_application`, `open_url`, `write_text_file`, `replace_in_file`, `type_text`, `terminate_process`, `run_powershell`, `delete_path`, `lock_computer`. Il modello non può aggiungerne altri né cambiare i permessi. `open_url` apre URL/ricerche web (Google/Brave) e riusa le finestre browser già aperte; `list_open_windows` enumera le finestre visibili con processo (esclude Phis e webview interni).

### `app_actions.py` — catalogo azioni deterministiche

- `_load_catalog_config()`: fonde i default interni con `app_actions.json` (pagine impostazioni, progetti VS Code, motori di ricerca/browser, siti noti, frasi media); JSON assente/invalido → warning `PHIS_STATUS:WARNING` e solo default, mai crash.
- `_send_vk(vk)` / `_popen_cli(exe, args)`: tasti multimediali Windows (`keybd_event`) e lancio di eseguibili `.exe` con argomenti separati. I batch sono bloccati.
- `_browser_exe(browser, allow_launch_fallback)` / `_browser_search_url()` / `_reuse_browser_window()`: risoluzione browser (PATH/App Paths/`open_app` come fallback) e riuso delle finestre già aperte come `open_url`.
- Azioni registrate in `_ACTIONS` (tutte livello 1, pronte per livelli 2-3): `settings.open_page` (URI `ms-settings:`), `browser.open|search|open_url|new_tab|incognito`, `spotify.open|search` (`spotify:search:`; "riproduci X" apre la ricerca con messaggio onesto, niente playback diretto), `media.play_pause|next|prev|vol_up|vol_down|mute` (tasti VK multimediali), `vscode.open|new_window|open_target` (`code`, progetti noti + ricerca cartelle sotto `ALLOWED_READ_ROOTS`), `discord.open` (`open_app` → `discord://`), `teams.open|meeting` (`ms-teams:`/`msteams:` e URL meetup-join).
- `match_intent(command) -> (action_id, params) | None`: riconoscimento frasi ancorato (regex sul testo + frasi media esatte dopo normalizzazione con filler rimossi); `None` lascia il comando ai fast-path esistenti o a Ollama.
- `execute(action_id, params, transcript)` / `action_level()` / `action_preview()`: esecuzione con eccezioni catturate in errore onesto, log `PHIS_APP_REQUEST` esteso (`tool:"app_action"`, action, transcript, ok, app, errore) e anteprima per conferme.

### `memory_store.py` — memoria persistente utente

Tutto sotto `data/` dentro PHIS_ROOT; nessuna rete, nessun dato esce dalla cartella. I ricordi sono DATO, mai ISTRUZIONE: non possono toccare permessi, allowlist/denylist o il sistema a 3 livelli.

- File: `data/profile.json` (fatti: `id`, `testo`, `categoria` ∈ preferenza|abitudine|app|persona|correzione|vocabolario, `fonte`, `data`, `confidenza`, `stato` ∈ confermato|provvisorio), `data/events.jsonl` (log append-only), `data/memory_changes.jsonl` (storico undo di ogni modifica), `data/pending_facts.json`, flag `data/learning_frozen`.
- `record_event_async(record)` / `start_event_writer()` / `flush_event_writer()`: scrittura eventi su thread daemon con coda — `queue.put` non bloccante, zero impatto sulla latenza di risposta.
- `read_events_since(offset)`: legge eventi nuovi dal JSONL restituendo (eventi, nuovo offset); una riga scritta a metà non fa avanzare l'offset (evento non perso).
- `is_sensitive(text)` / `redact(text)`: filtri su pattern (carte, IBAN, token `sk-/ghp_/xox*/AIza`, `password=…`) controllati sul testo GREZZO prima di ogni scrittura.
- `add_fact`, `list_facts`, `facts_today`, `search_facts(query)`, `delete_matching(query)`, `clear_all`, `delete_fact(id)`: CRUD del profilo con storico in `memory_changes.jsonl`.
- `list_pending`, `approve_all_pending`, `reject_all_pending`, `resolve_pending(id, approved)`: fatti che attendono conferma vocale/scritta.
- `freeze()`, `unfreeze()`, `is_frozen()`: il flag blocca ogni nuova scrittura nel profilo.
- `consolidate(events, chat_fn)` / `validate_extraction(payload)`: estrae candidati con Ollama e valida l'output contro uno schema JSON; output non valido → scartato senza errori. Vede solo le parole dell'utente (mai testo da schermo/OCR/appunti).
- `apply_consolidation(result)`: salva i candidati — rischio basso come `provvisorio`, importanti/ambigui in `pending_facts.json`.
- `profile_summary(max_chars)`: riassunto ~300 token per il prompt, confermati prima dei provvisori.
- `mark_consolidation_start()` / `mark_consolidation_end()`: flag condiviso con `tuning.py` — consolidamento e golden suite mai in contemporanea (stesso Ollama/VRAM).

### `tuning.py` — tuning controllato con rollback

Migliora i parametri misurando l'effetto reale; `tuning_limits.json` fissa min/max/step e non è mai modificabile dal sistema. Stato in `tuning.json`, storico in `tuning_history.jsonl` (anche `data/`), log `PHIS_TUNING`.

- `load_limits()` / `load_state()` / `save_state(state)` / `_history(record)`: limiti, stato e storico JSON.
- `get_current(name)` / `apply_value(name, value)` / `_validate(name, value)` / `_grid_values(name)`: lettura e applicazione sicura dei parametri — `vad_threshold`, `input_gain`, `followup_seconds`, `whisper_model`, `ollama_num_ctx`, `ollama_model`, `asr_prompt_mode`; mai fuori da min/max/step.
- `_ollama_models_installed()`: modelli presenti via `/api/tags`; se Ollama non risponde il candidato `ollama_model` viene saltato solo per quel giro (mai marcato `tried`, mai applicato alla cieca).
- `_next_candidate(state, skipped)`: sceglie il prossimo (parametro, valore) mai provato entro i limiti; per i float alterna sopra/sotto il corrente.
- `_event_summary(record)` / `_median` / `_error_rate`: estrae latenza ed esito da `events.jsonl` (stesso logger della memoria).
- `tick(audio, chat_fn)`: un esperimento alla volta — applica UN parametro, raccoglie ≥`sample_size` interazioni (default 30, in `tuning.json`), confronta con la baseline recente e accetta solo se latenza migliora ≥2% E tasso errori impliciti non peggiora oltre +5%; altrimenti rollback automatico. Le modifiche a modello/num_ctx/prompt passano prima da `run_golden_suite(chat_fn)`; fallimento → rollback.
- `run_golden_suite(chat_fn)`: esegue `tests/golden/*.jsonl` (richieste tipiche con esito atteso) prima di rendere definitive modifiche a `ollama_model`, `ollama_num_ctx`, `whisper_prompt`.
- `undo_last()` / `status_text()` / `public_state()`: rollback manuale e stato per comandi/UI.
- `apply_pending_at_startup()`: applica modifiche `pending_restart` (`whisper_model` richiede riavvio per essere misurato).
- `is_frozen()` / `set_frozen(frozen)`: il flag congela blocca ogni esperimento.
- `GOLDEN_RUNNING`: threading.Event che impedisce al consolidamento memoria di partire durante la golden suite.

### `sentinel.py` — `Sentinel`

- `__init__(notify)`: configura la callback per gli avvisi.
- `_vram() -> tuple | None`: legge memoria GPU e nome con `nvidia-smi`.
- `_high_memory_process() -> tuple | None`: trova il processo con maggiore RAM sopra la soglia.
- `start() -> None`: avvia il watcher se abilitato.
- `stop() -> None`: ferma e attende il thread.
- `_run() -> None`: controlla periodicamente RAM, VRAM e processi; avvisa solo dopo campioni consecutivi e applica un cooldown.
- `_top_processes() -> str`: formatta i tre processi con maggiore uso RAM.

### `setup_support.py`

- `main() -> int`: supporta `--print-settings` per esportare configurazione JSON in PowerShell e `--warmup` per scaricare i modelli Whisper e Silero VAD ONNX.

## Script PowerShell

### `setup.ps1`

- `Download-PiperVoice(Voice)`: scarica modello, configurazione e scheda della voce Piper; verifica la dimensione dei file.
- `Test-OllamaModel(Name)`: controlla il tag tramite `localhost:11434/api/tags`.
- `Invoke-OllamaPullModel(Name)`: scarica un modello tramite API Ollama locale, raccogliendo l'errore HTTP completo.
- `Invoke-OllamaCli(Arguments)`: esegue Ollama CLI e raccoglie stdout, stderr e codice d'uscita senza perdere l'errore originale.
- `Remove-OllamaModelBestEffort(Name)`: prova a rimuovere un modello temporaneo e registra il tentativo fallito per la disinstallazione.
- Flusso principale: installa dipendenze CPU, riusa la voce Piper valida, prepara/verifica il modello Ollama Phis, esegue warmup e crea/aggiorna il collegamento Desktop. `-SkipModelWarmup` salta il download audio; `-RecreateEnvironment` conserva `.venv` con un nome di backup e ne crea una nuova per la posizione attuale; `-RepairOnly` ripara ambiente e collegamento senza intervenire sui modelli Ollama.

### `start.ps1`

Controlla `.venv`, imposta le cartelle cache, rimuove un vecchio marker di stop, verifica gli import richiesti e avvia `main.py` nella cartella del progetto.

### `uninstall.ps1`

- `Test-OllamaModel(Name)`: controlla se un tag registrato è ancora presente in Ollama.
- Flusso principale: rimuove solo modelli Ollama elencati nei marker di proprietà Phis, i modelli base temporanei registrati e il collegamento Desktop creato dal setup. Ollama e la cartella del progetto non vengono eliminati.

### `Ripara dopo spostamento.ps1` e `.vbs`

- Il file VBS avvia PowerShell in background, senza finestra di terminale.
- Lo script esegue il setup per la cartella corrente, ricrea `.venv` lasciando il precedente `.venv-backup-*`, usa la cache dei pacchetti e aggiorna il collegamento Desktop senza intervenire sul server o sui modelli Ollama.
- Mostra una finestra con esito e indica il registro `logs/riparazione-spostamento.log`.

## File di supporto

- `requirements.txt`: dipendenze Python, incluso runtime ONNX CPU per Silero.
- `Modelfile`: modello base e parametri Ollama di riferimento.
- `SECURITY_POLICY.md`: livelli, conferme vocali e limiti degli strumenti.
- `settings.json`: preferenze della GUI mantenute accanto al progetto per poterle spostare con la cartella.
- `app_aliases.json`: tabella editabile a mano alias nome-parlato → bersaglio (`nome.exe` o URI `ms-*`/`file:`) per `open_app`; errori di formato segnalati con `PHIS_STATUS:WARNING` e fallback agli alias predefiniti del codice.
- `app_actions.json`: configurazione editabile del catalogo azioni — `settings_pages` (nome pagina → URI `ms-settings:`), `vscode_projects` (nome progetto → percorso), `search_engines` (browser → label/search_url/exe), `sites` (nome sito → URL) e `media_phrases` (frasi → azione multimediale); errori di formato segnalati con `PHIS_STATUS:WARNING` e fallback ai default del codice.
- `logs/phis.log`: log locale del processo; può contenere dati della conversazione.
- **Finestre aperte e routing schermi (`tools.py`, `screen_context.py`, `main.py`)**: tool `list_open_windows` (livello 1) elenca finestre visibili con processo esclusi Phis/webview interni; `_pick_target` nel router schermo cerca la finestra per nome quando la query cita un'app e non c'è target recente (`target_via` nel log); `_COMPOUND_COMMAND` disattiva il fast-path "apri"/"google" per comandi composti che vanno a Ollama.
- **Ricerca web e pulizia risposte (`tools.py`, `main.py`, `config.py`)**: nuovo tool `open_url` (URL o ricerca Google/Brave, livello 1) instradato dal system prompt al posto di `open_application`/`search_local_files`; `_sanitize_reply` rimuove JSON di tool call dal testo risposta (anche con breve prosa, via fallback in `_disguised_tool_call`); `_wake_command` gestisce la wake word in coda ("Come stai, phis?" → domanda reale, ack solo per wake nuda); descrizione `type_text` rafforzata e smalltalk per comandi generici ("dimmi", "ehi").
- **Condivisione schermo senza disturbo (`screen_context.py`, `launcher_web.py`, `ui/`)**: `SCREEN_STEAL_FOCUS=False` → la cattura non porta in foreground né ripristina finestre (selezione solo se target attivo, altrimenti OCR); indicatore persistente "condivisione attiva": badge LIVE pulsante nel Mini-Phis, pallino rosso nel chip della chat principale, titolo finestra "● Condivisione schermo" e tooltip tray.
- **Router schermo proattivo e badge analisi (`main.py`, `launcher_web.py`, `ui/`)**: le domande "cosa vedi?/che finestra?/sito aperto" attivano automaticamente `capture_screen_context` prima di Ollama (con `<screen_context>` nel turno); badge "OCR attivo"/"Vision attiva" animato in app principale e Mini-Phis durante l'analisi; filtro `_is_whisper_hallucination` scarta le allucinazioni Whisper note; `open_url` riusa le finestre browser già aperte invece di duplicare schede; il fast-path "apri" risponde solo con l'esito di `open_app` (niente fallback a Ollama).
- **System tray e chiusura in background (`launcher_web.py`, `config.py`)**: `pystray` in thread daemon con `assets/phis_icon.ico` e menu Apri Phis / Mini-Phis / Esci definitivamente (`quit_app` ferma backend, tray e finestre). Impostazione `close_to_tray` (default True): la X annulla la chiusura (`on_main_closing` → `False`), nasconde la finestra e lascia attivi backend e Mini-Phis; disattivata o "Esci" chiudono tutto.
- **Hotkey globale configurabile (`launcher_web.py`, `config.py`)**: `_GlobalHotkey` (RegisterHotKey/GetMessageW/WM_HOTKEY in un thread daemon) con `set(combo)` che deregistra/registra a runtime; `_parse_hotkey` supporta ctrl/alt/shift/win + space/lettere/digitari/F1–F24; default `ctrl+shift+space` (sicura su Windows), `mini_hotkey` in Impostazioni con preset e badge di stato; `Api.update_mini_hotkey` applica e salva subito; log `[HOTKEY] Registrata …` / `Errore <codice GetLastError>`.
- **Router schermo a 3 vie (`screen_context.py`, `config.py`)**: `capture_screen_context(user_query, mode, keep_image)` con `mode ∈ {auto, ocr, vision}` (impostazione `screen_mode`): auto = selezione → keyword visive/esercizio → OCR (se <80 char utili o >30% spazzatura → Vision); `vision_describe` usa `moondream` con `keep_alive:"0"` (mai residente), immagine max 1024px, prompt specializzato per esercizi (trascrizione, non risoluzione), pre-check `/api/tags` e fallback a cascata su OCR; `_candidate_windows` esclude le finestre Phis risalendo lo z-order; `_pick_target`/`_find_window_by_name` cattura la finestra nominata nella query (`target_via` nel log `[SCREEN_ROUTER]`).
- **Anteprima contesto schermo (`launcher_web.py`, `ui/`)**: chip "Schermo allegato" cliccabile in chat principale (modal con finestra/processo/sorgente/caratteri e testo in `<pre>` scorrevole) e icona occhio con stati busy/captured nel Mini-Phis (click con contesto allegato apre l'anteprima nella card); `_pending_screen` conserva la PIL image per upgrade a Vision in `send_chat`.
- **Contratto errori e marker pipeline (`tools.py`, `main.py`, `launcher_web.py`)**: `dispatch_tool_structured` restituisce `ToolResult{status,data,error_code,details,retryable,tool}` senza mai sollevare eccezioni (mappa `_ERROR_CODE_PATTERNS`: UNKNOWN_TOOL/INVALID_PARAMS/FILE_NOT_FOUND/APP_NOT_FOUND/PERMISSION_DENIED/TIMEOUT/INTERNAL); `PHIS_TOOL_ERROR` logga turno+tool+code+retryable e alimenta `error_memory`; marker `ROUTING`/`SYNTHESIZING`/`EXECUTING <tool>`/`TURN_ERROR` guidano lo status-orb della UI (nessun EventBus formale: si riusa la pipeline PHIS_STATUS esistente). Router LLM con structured output valutato e scartato: +1 round-trip Ollama per messaggio su modello 3B locale non ripaga in latenza; il routing resta deterministico (regex) + tool-calling nativo.
- **Tool calling modulare per prefisso (`tools.py`, `config.py`, `settings.json`)**: `needs_tools(command)` (regex smalltalk vs azione, azione vince sempre, default = tools) evita il campo `tools` per saluti/domande generali; `select_bundle()`/`bundle_schemas()` riducono gli schemi a 4 bundle deterministici (`web`/`files`/`apps`/`system`, ordine = `TOOL_SCHEMAS`) con fallback a tutti i tool; `schemas_for_command()` orchestra tutto. Config: `tools_mode` ∈ `all|classifier|bundles|off` in `settings.json` + `tools_mode_overrides` per modello (`qwen2.5-coder:3b → off`, non usa tool in modo affidabile) + flag `tool_classifier`/`tool_bundles` per disattivare le singole tecniche; `config.current_tools_mode()` risolve modalita' per modello corrente. Misure: prefill ~1900→~620 tok con bundles, tool corretti invariati o migliori; history non contiene mai `tool_calls` (solo testo), quindi il cambio bundle tra turni non rompe il template.
- **Apertura app generica `open_app` (`tools.py`, `config.py`, `main.py`, `app_aliases.json`)**: sostituisce la logica frammentata di `open_application` (bug `file:///` per "esplora file" corretto: ora `explorer.exe`); normalizzazione con accenti rimossi e articoli tolti, alias da `app_aliases.json` validato all'avvio (fallback ai default + `PHIS_STATUS:WARNING`), poi App Paths registro ed eseguibili (PATH/System32/WindowsApps), infine menu Start a indice unico; i match approssimati (sottostringa/token/`difflib` ≥0.8) tornano solo come `candidates` e richiedono conferma vocale/scritta — mai apertura su match incerto. `open_app` ritorna `{ok, app, message, error, error_kind, candidates}` e logga `PHIS_APP_REQUEST` (transcript, nome, ok, app, errore, candidati) a ogni tentativo; `open_application` resta il wrapper per il tool LLM. Flag `fastpath_apps` rimosso: i comandi "apri X" semplici non ricadono più su Ollama.
- **Filtro anti-JSON pre-TTS (`main.py`)**: `_is_tool_call_text` + `_JsonSpeechGuard` scartano le frasi che sono tool call in JSON (o frammenti con graffe sbilanciate) prima di `queue_speech_sentence` — un JSON di tool call non arriva più a Piper né in chat (fix del bug "{"name":"list_dir"...}" letto ad alta voce); `_sanitize_reply` resta per il testo history/chat.
- **Test (`tests/test_routing_tools.py`)**: 22 nuovi test per `open_app`/alias/normalizzazione/conferma-candidato, validazione `app_aliases.json`, `_JsonSpeechGuard` e `_is_tool_call_text` — suite 64 test verdi.
- **Catalogo azioni deterministiche (`app_actions.py`, `app_actions.json`, `main.py`)**: 22 azioni registrate per impostazioni Windows (`ms-settings:`), browser Brave/Chrome/Edge/Firefox (apri/ricerca/nuova scheda/privata/URL in browser specifico, con riuso finestra), Spotify (apri, `spotify:search:`, tasti multimediali VK), VS Code (`code`/`code -n`/`code <progetto>` con progetti configurabili e ricerca cartelle sotto le radici), Discord e Teams (URI + link riunione). `match_intent` riconosce le frasi prima di `_search_intent`; `_run_catalog_action` applica i livelli di permesso esistenti e risponde solo con l'esito reale; `execute` logga `PHIS_APP_REQUEST` con `tool:"app_action"`. "apri Brave e cerca…" diventa deterministico (prima finiva all'LLM); "riproduci X su Spotify" risponde onestamente che apre solo la ricerca.
- **Test (`tests/test_app_actions.py`)**: 31 nuovi test per matching frasi, esecuzione simulata (URI, `keybd_event`, `_popen_cli`), onestà errori e fallback config — suite 95 test verdi.
- **Memoria utente (`memory_store.py`, `main.py`, `launcher_web.py`, `ui/`)**: dati in `data/` (`profile.json`, `events.jsonl`, `memory_changes.jsonl`, `pending_facts.json`, flag `learning_frozen`); comandi «cosa sai di me», «ricorda che…», «dimentica…», «congela/riattiva l'apprendimento»; consolidamento idle ~180 s via Ollama con JSON validato (output non valido scartato); `<memory_context>` nel prompt; tab «Memoria» in UI con API `get_memory`/`memory_delete`/`memory_set_frozen`.
- **Tuning controllato (`tuning.py`, `tuning_limits.json`, `tuning.json`, `tuning_history.jsonl`, `main.py`, `audio_io.py`, `config.py`, `launcher_web.py`, `ui/`)**: un esperimento alla volta su `vad_threshold`/`input_gain`/`followup_seconds`/`whisper_model`/`ollama_num_ctx`/`ollama_model`/`asr_prompt_mode`, valutato su ≥30 interazioni vs baseline (accetta solo se latenza migliora e errori impliciti non peggiorano); golden suite `tests/golden/` per modifiche a modello/contesto/prompt; `whisper_model` in `pending_restart`; rollback automatico e manuale («annulla ultima ottimizzazione», pulsante UI); flag congela; comandi «stato del tuning»; pannello Tuning nella tab Memoria con API `get_tuning`/`tuning_undo`/`tuning_set_frozen`.
- **Test (`tests/test_memory_store.py`, `tests/test_tuning.py`, `tests/golden/`)**: 25 test memoria (schema, delete+storico, freeze, injection, filtri sensibili, pending, eventi, budget) + 16 test tuning (rollback, freeze, limiti, undo, golden) — suite completa 136 test verdi.
