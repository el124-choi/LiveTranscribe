"""LiveTranscribe — live transcription with local semantic highlighting.

A Flask web app that:
  * records microphone audio in a background thread,
  * transcribes it with Whisper (via faster-whisper when available),
  * streams each transcribed chunk to the UI immediately as it arrives,
  * holds subtitles in memory during the session and only writes them to
    SQLite when the user presses Stop,
  * serves a UI to watch live subtitles and browse previous sessions.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timezone

from flask import Flask, render_template, request, jsonify

import numpy as np
import pyaudio

try:
    from faster_whisper import WhisperModel  # type: ignore

    _WHISPER_BACKEND = "faster-whisper"
except Exception:  # pragma: no cover - fallback if faster-whisper missing
    import whisper  # type: ignore

    _WHISPER_BACKEND = "whisper"

from database import (
    init_db,
    create_session,
    end_session,
    save_subtitles,
    get_sessions,
    get_session_subtitles,
)
from semantic import highlight_html

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

app = Flask(__name__)

# --------------------------------------------------------------------------- #
# Audio / transcription configuration
# --------------------------------------------------------------------------- #
CHUNK = 1024
RATE = 16000
FORMAT = pyaudio.paInt16
CHANNELS = 1
TRANSCRIPTION_INTERVAL = 1.0  # seconds of audio per transcription pass
WHISPER_MODEL_SIZE = "base.en"  # use "tiny.en" / "distil-large-v3" for speed/accuracy trade-off

# --------------------------------------------------------------------------- #
# Shared state
# --------------------------------------------------------------------------- #
whisper_model = None
audio_buffer = bytearray()
buffer_lock = threading.Lock()

# In-memory session state (NOT persisted until Stop is pressed)
current_session_id: int | None = None
live_subtitles: list[dict] = []
live_lock = threading.Lock()
subtitle_counter = 0

stop_event: threading.Event | None = None
worker_thread: threading.Thread | None = None
recorder_thread: threading.Thread | None = None


# --------------------------------------------------------------------------- #
# Audio capture
# --------------------------------------------------------------------------- #
def _load_whisper() -> None:
    global whisper_model
    if whisper_model is None:
        logger.info("Loading Whisper model (%s, backend=%s) ...", WHISPER_MODEL_SIZE, _WHISPER_BACKEND)
        if _WHISPER_BACKEND == "faster-whisper":
            whisper_model = WhisperModel(WHISPER_MODEL_SIZE, compute_type="int8")
        else:
            whisper_model = whisper.load_model(WHISPER_MODEL_SIZE)
        logger.info("Whisper model loaded.")


def _record_audio() -> None:
    global audio_buffer
    p = pyaudio.PyAudio()
    stream = p.open(
        format=FORMAT,
        channels=CHANNELS,
        rate=RATE,
        input=True,
        frames_per_buffer=CHUNK,
    )
    logger.info("Audio stream started.")
    try:
        while stop_event is not None and not stop_event.is_set():
            try:
                data = stream.read(CHUNK, exception_on_overflow=False)
            except OSError:
                break
            with buffer_lock:
                audio_buffer.extend(data)
    finally:
        stream.stop_stream()
        stream.close()
        p.terminate()
        logger.info("Audio stream stopped.")


def _transcribe_audio(audio_np: np.ndarray) -> str:
    if _WHISPER_BACKEND == "faster-whisper":
        segments, _info = whisper_model.transcribe(audio_np, beam_size=1, vad_filter=True)
        return "".join(segment.text for segment in segments).strip()

    transcription = whisper_model.transcribe(audio_np, fp16=False, beam_size=1)
    return transcription["text"].strip()


def _transcription_worker() -> None:
    """Transcribe audio chunks and append each result to the live session list."""
    global live_subtitles, subtitle_counter
    _load_whisper()
    logger.info("Transcription worker started.")
    try:
        while stop_event is not None and not stop_event.is_set():
            if stop_event.wait(TRANSCRIPTION_INTERVAL):
                break

            with buffer_lock:
                if len(audio_buffer) == 0:
                    continue
                raw_bytes = bytes(audio_buffer)
                audio_buffer.clear()

            audio_np = (
                np.frombuffer(raw_bytes, dtype=np.int16).astype(np.float32) / 32768.0
            )
            if len(audio_np) < RATE * 0.5:
                continue

            try:
                text = _transcribe_audio(audio_np)
            except Exception as exc:
                logger.error("Transcription error: %s", exc)
                continue

            if text:
                html = highlight_html(text)
                entry = {
                    "id": f"live-{subtitle_counter}",
                    "raw_text": text,
                    "highlighted_html": html,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                }
                with live_lock:
                    subtitle_counter += 1
                    live_subtitles.append(entry)
                logger.info("Streamed subtitle (%d chars): %s", len(text), text)
    finally:
        logger.info("Transcription worker stopped.")


# --------------------------------------------------------------------------- #
# Session lifecycle
# --------------------------------------------------------------------------- #
def start_session() -> dict:
    """Begin a new transcription session. Clears any previous in-memory subtitles."""
    global current_session_id, live_subtitles, subtitle_counter, stop_event
    global worker_thread, recorder_thread, audio_buffer

    if current_session_id is not None:
        return {"started": False, "running": True, "session_id": current_session_id}

    # Fresh in-memory state for this session
    stop_event = threading.Event()
    live_subtitles = []
    subtitle_counter = 0
    audio_buffer = bytearray()

    # Persist an empty session row so we have an id to attach subtitles to on stop
    current_session_id = create_session()

    worker_thread = threading.Thread(target=_transcription_worker, daemon=True)
    recorder_thread = threading.Thread(target=_record_audio, daemon=True)
    worker_thread.start()
    recorder_thread.start()
    return {"started": True, "running": True, "session_id": current_session_id}


def stop_session() -> dict:
    """Stop transcription, persist subtitles to SQLite, and close the session."""
    global current_session_id, stop_event, live_subtitles

    if current_session_id is None:
        return {"stopped": False, "running": False, "session_id": None}

    if stop_event is not None:
        stop_event.set()

    saved = 0
    with live_lock:
        subtitles_to_save = list(live_subtitles)
        live_subtitles = []

    if subtitles_to_save:
        saved = save_subtitles(current_session_id, subtitles_to_save)

    ended = end_session(current_session_id) if current_session_id else False
    session_id = current_session_id
    current_session_id = None

    return {"stopped": True, "running": False, "session_id": session_id, "saved": saved}


def session_status() -> dict:
    with live_lock:
        subs = list(live_subtitles)
    return {
        "running": current_session_id is not None,
        "session_id": current_session_id,
        "subtitles": subs,
        "count": len(subs),
    }


# --------------------------------------------------------------------------- #
# Flask routes
# --------------------------------------------------------------------------- #
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/session/status", methods=["GET"])
def api_session_status():
    return jsonify(session_status())


@app.route("/api/session/start", methods=["POST"])
def api_start():
    return jsonify(start_session())


@app.route("/api/session/stop", methods=["POST"])
def api_stop():
    return jsonify(stop_session())


@app.route("/api/sessions", methods=["GET"])
def api_sessions():
    return jsonify({"sessions": get_sessions()})


@app.route("/api/sessions/<int:session_id>/subtitles", methods=["GET"])
def api_session_subtitles(session_id: int):
    return jsonify({"subtitles": get_session_subtitles(session_id)})


# --------------------------------------------------------------------------- #
# Entrypoint
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    init_db()
    app.run(host="127.0.0.1", port=5000, debug=True, threaded=True, use_reloader=False)
