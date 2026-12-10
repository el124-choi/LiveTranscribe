# LiveTranscribe

Live transcription program with semantic analysis for the University of Sheffield's Hacksessible project 2025 iteration.

## Features

* **Live transcription** of microphone audio using Whisper (`base.en`), running in a background thread.
* **Local, phrase-aware semantic analysis** that highlights transcript words:
  * 🔴 **red** — negative semantics (errors, problems, urgencies, apologies)
  * ⚪ **grey** — neutral semantics (fillers, hesitations, uncertainty)
  * 🟢 **green** — positive semantics (confirmations, agreements, positives)
* **Web UI** (Flask) to watch live subtitles in real time.
* **Local SQLite database** (`transcriptions.db`) persists every subtitle with its highlighted HTML and timestamp.
* **Delete** individual subtitles or clear all from the UI.

## Semantic model

A lightweight local model (`sentence-transformers all-MiniLM-L6-v2`) compares short two-to-four-word phrases against semantic prototypes when available. This provides context for ambiguous words (for example, “right now” versus “that is right”). If it cannot be installed or there is no network access, the app falls back to exact phrase and keyword rules so it keeps working offline.

## Requirements

Python 3.10+. Install dependencies:

```bash
pip install -r requirements.txt
```

`pyaudio` may require system PortAudio headers on some platforms.

## Run

```bash
python app.py
```

Then open http://127.0.0.1:5000 in your browser, click **Start transcription**, and speak. Subtitles appear live, colour-highlighted by semantics, and are saved to `transcriptions.db`. Use the delete button on any subtitle to remove it, or **Clear all subtitles** to empty the database.

## Project structure

```
app.py              Flask app + background transcription worker
database.py         SQLite persistence layer
semantic.py         Local semantic analyser (red/grey/green)
templates/index.html
static/style.css
static/app.js
requirements.txt
transcriptions.db   created at runtime (gitignored)
```
