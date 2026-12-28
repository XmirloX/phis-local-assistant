# Limiti hardware e scelte architetturali di Phis

Phis è progettato per girare **localmente** su un PC con **4 GB di VRAM**
(GPU consumer mid-range) senza degradare la responsiveness del sistema.
Questo documento spiega le scelte imposte da quel vincolo: sono decisioni
deliberate, non funzionalità mancanti.

## Cosa sta in VRAM e cosa no

| Componente | Dove gira | Persistenza in memoria |
|---|---|---|
| Whisper (ASR) | CPU, int8 | modesto, sempre pronto dopo il warmup |
| Silero VAD | CPU | sempre attivo, leggero |
| Piper (TTS) | CPU | ONNX piccolo, `use_cuda=False` |
| Ollama chat (`llama3.2` / `phis-uncensored`) | GPU se disponibile | `keep_alive` configurabile (default `5m`, attualmente `15m` in `settings.json`) |
| **Vision `moondream`** | GPU/CPU **solo on-demand** | **`keep_alive: "0"` → scaricato subito dopo ogni uso** |

La regola d'oro: **un modello VLM non resta mai residente**. La visione
viene usata solo quando serve davvero (grafici, esercizi, immagini, OCR
povero) e Ollama lo scarica appena ha risposto. A riposo occupa zero VRAM.
Vedi `VISION_MODEL_NAME`, `VISION_KEEP_ALIVE`, `VISION_MAX_DIM` (1024 px)
in `config.py`.

## Scelte escluse per limiti hardware

- **Nessun fine-tuning locale**: addestrare o fare RAG pesante richiederebbe
  VRAM e pipeline non sostenibili su 4 GB; la "memoria" è `error_memory`
  (regex + `.runtime/lessons.json`) e la cronologia chat limitata.
- **Nessun RAG vettoriale**: niente embedding model + indice; la ricerca
  file è `search_local_files`/`read_text_file` diretti su disco.
- **Nessun TTS neurale pesante**: Piper ONNX CPU è voluto — XTTS/XTTS-v2 o
  modelli simili non entrerebbero nel budget VRAM insieme a Ollama.
- **Nessun modello >3-4B di default**: `qwen2.5-coder:3b`/`llama3.2` sono
  il punto di equilibrio qualità/latenza su 4 GB; `OLLAMA_CONTEXT=8192`
  tiene il KV cache contenuto.
- **Vision su richiesta, non continua**: l'analisi schermo usa prima la
  selezione utente e l'OCR CPU (`Windows.Media.Ocr`); `moondream` parte
  solo se l'OCR è povero o la query contiene keyword visive — il router
  è deterministico in Python, nessuna chiamata extra all'LLM per decidere.
- **Nessuna traduzione del prompt in cinese per risparmiare token**:
  trick valutato e scartato — con modelli piccoli locali (3B–4B) la doppia
  traduzione it→zh→it aggiunge latenza e rischio di perdita di precisione
  tecnica superiore al risparmio di token ottenuto.
- **Whisper CPU int8**: CUDA locale disattivato perché DLL incomplete
  possono impedire l'avvio di Python; `small` resta un'opzione CPU.

## Conseguenze pratiche

- Primo uso di Vision: `ollama pull moondream` (~1.7 GB) e qualche secondo
  di caricamento ogni volta — è il prezzo di non tenerlo sempre in RAM.
- Se `moondream` non è installato o va in timeout, il router ricade
  sull'OCR senza bloccare Phis (errore chiaro nel Registro tecnico).
- Se in futuro la VRAM aumenta, i punti di leva sono: `VISION_KEEP_ALIVE`
  ("0" → "2m" per sessioni multi-domanda), `OLLAMA_KEEP_ALIVE`,
  `VISION_MAX_DIM`, e la whitelist `OLLAMA_MODEL_CANDIDATES` in `config.py`.
