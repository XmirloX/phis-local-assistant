# Phis

[Italiano](README.md) · **English**

A voice and chat assistant for Windows, running its models locally through [Ollama](https://ollama.com).

> **Phis speaks and understands Italian only.** The interface, voice and commands are in Italian.

> **Experimental project.** Phis can open programs, write files and type on your PC. Read [Security](#security) before using it.

## How it was built

Phis is my own project. The decisions, solutions and features were designed by me. To build it, I managed several AI coding agents and split the tasks among them.

## Features

- Voice conversation (wake word "Phis") or text chat, with streamed spoken replies.
- Opens apps and websites, and runs a catalogue of actions for browsers, Spotify, VS Code, Discord, Teams and Windows Settings.
- Reads the clipboard and text files in allowed folders; writes TXT and CSV files after confirmation.
- Reads the screen on request (OCR or a vision model), with a preview before sending.
- Local memory that you can inspect and delete.
- Main window, compact Mini-Phis bar (`Ctrl+Shift+Space`), and RAM and VRAM monitoring.

## Requirements

- Windows 10 or 11
- Python 3.11 with the Python Launcher (`py`)
- Ollama installed and running
- Designed for a GPU with 4 GB of VRAM; enough free VRAM is needed to load the model
- An Internet connection during installation

## Installation

1. Download or clone the repository and open its folder.
2. Make sure Ollama is running.
3. In PowerShell:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\setup.ps1
```

4. Open the Desktop shortcut and press **Avvia ascolto** (start listening).

`setup.ps1` creates the `.venv` environment, installs the dependencies, downloads Whisper, Silero VAD and the Piper voice `it_IT-paola-medium`, and creates the `phis-uncensored` model in Ollama.

`setup.ps1` stores your Windows user name in `settings.json` (`owner_windows_user`): if Phis is started from another account, it locks the session. Leave the field empty to disable this check.

`.\start.ps1` starts the voice engine only, without the graphical interface.

### Optional component

```powershell
ollama pull moondream   # screen reading with Vision
```

## Model

The default model is derived from `feadxus/Llama-3.2-3B-Instruct-abliterated`, a third-party variant of Llama 3.2 with the original model's refusals removed. It can produce content the original model would not. You can pick another model installed in Ollama from **Impostazioni** (Settings).

## Privacy

- Model requests go to the Ollama instance on your PC.
- Searches and websites you open go through your browser and search engine.
- `data/` holds memory and conversation history; `logs/` may contain requests and replies. Both are excluded from Git: do not share them without checking them first.

## Security

- Writing files, typing and closing processes require confirmation, as do web addresses proposed by the model. Destructive actions are disabled.
- Reading files and the clipboard and opening apps happen **without confirmation**, as do websites you ask for with a direct command. Malicious text read by Phis (file, clipboard, screen) could influence the model's replies.
- Voice confirmation does not recognise who is speaking: anyone the microphone can hear can confirm.
- Do not run Phis as administrator.

Details in [SECURITY_POLICY.md](SECURITY_POLICY.md) (Italian).

## Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

## Uninstall

Run `.\uninstall.ps1`, then delete the folder.

## License

[GPL-3.0](LICENSE). The Piper voices and the models downloaded during installation have their own licenses.
