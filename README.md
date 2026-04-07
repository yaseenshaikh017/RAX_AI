# RAX — Local-First AI Operating Layer for macOS

<p align="center">
  <strong>An ultra-low-latency, privacy-first, always-on AI desktop assistant.</strong>
</p>

---

## What is RAX?

RAX is a local-first AI operating layer for macOS that combines:

- **Ultra-fast deterministic command routing** for common desktop actions
- **Local LLM reasoning** (Ollama) for complex/ambiguous queries
- **Always-on voice pipeline** (wake word → STT → execute → TTS)
- **A cinematic Tauri/React HUD** with real-time state animations
- **Strong safety guardrails** with a 3-tier permission system
- **Self-improving adaptive learning** based on usage patterns

## Quick Start

### 1. Set up the backend

```bash
cd backend
python3 -m venv venv
source venv/bin/activate
pip install -r ../requirements.txt
```

### 2. Copy environment config

```bash
cp ../.env.example ../.env
# Edit .env with your preferences
```

### 3. Run RAX in text mode

```bash
python main.py --text
```

### 4. (Optional) Install Ollama for LLM reasoning

```bash
brew install ollama
ollama serve &
ollama pull llama3.2:3b
```

### 5. (Optional) Set up the UI

```bash
cd ../ui
npm install
npm run tauri dev
```

## Text Mode Commands

Try these in text mode (`python main.py --text`):

```
open Chrome
open Spotify
open Gmail
open my downloads folder
open VS Code
set timer for 20 minutes
remind me to check email in 45 minutes
start work mode
mute
undo
what did you do last
open Chrome and Spotify
```

## Architecture

```
┌─────────────────────────────────────────────────────┐
│                    RAX Main Loop                     │
├─────────┬───────────┬───────────┬───────────────────┤
│  Audio  │  Router   │ Execution │    State          │
│  Wake   │  Intent   │ Actuator  │    World State    │
│  STT    │  FastPath │ OS Bridge │    Proactive      │
│  TTS    │  Planner  │ Undo Mgr  │    Behavior       │
├─────────┴───────────┴───────────┴───────────────────┤
│              Event Bus (Pub/Sub)                     │
├─────────────────────────────────────────────────────┤
│  SQLite DB │ Resolver/Index │ Confidence │ Learning  │
└─────────────────────────────────────────────────────┘
```

## Permission Levels

| Level | Name | Behavior | Examples |
|-------|------|----------|----------|
| 1 | AUTO | Execute immediately | Open app, open URL, set timer |
| 2 | CONFIRM | Spoken/UI confirmation | Close app, create folder |
| 3 | STRICT | Hard block, explicit auth | Delete file, shell command |

## Project Structure

```
RAX/
├── backend/
│   ├── main.py              # Entry point
│   ├── core/                # Config, logging, events, permissions
│   ├── audio/               # Wake, STT, TTS
│   ├── router/              # Intent parser, fast-path, planner
│   ├── resolver/            # Fuzzy indexer, context, confidence
│   ├── execution/           # OS adapters, actuator, undo
│   ├── memory/              # SQLite, history, preferences
│   ├── state/               # World state engine
│   ├── behavior/            # Personality modes
│   ├── proactive/           # Suggestion engine
│   └── llm/                 # Ollama client
├── ui/                      # Tauri + React frontend
├── data/                    # SQLite database (auto-created)
├── logs/                    # JSON log files (auto-created)
├── assets/                  # Sounds, icons
├── .env.example
├── requirements.txt
└── README.md
```

## License

Private project. All rights reserved.
