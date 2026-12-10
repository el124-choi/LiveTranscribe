"""LiveTranscribe — live transcription with local semantic highlighting.

A Flask web app that:
  * records microphone audio in a background thread,
  * transcribes it with Whisper (base.en),
  * runs each word through a local lightweight semantic analyser that colours
    words red (negative), grey (neutral) or green (positive),
  * persists every subtitle to a local SQLite database,
  * serves a UI to watch live subtitles and delete saved ones.
"""

from __future__ import annotations

import logging
import threading
import time

from flask import Flask, render_template, request, jsonify

import numpy as np
import pyaudio

try:
    # faster-whisper (CTranslate2) is much faster than openai-whisper on CPU
    from faster_whisper import WhisperModel  # type: ignore

    _WHISPER_BACKEND = "faster-whisper"
except Exception:  # pragma: no cover - fallback if faster-whisper missing
    import whisper  # type: ignore

    _WHISPER_BACKEND = "whisper"

from database import (
    add_subtitle,
    clear_subtitles,
    delete_subtitle,
    get_subtitles,
    init_db,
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
TRANSCRIPTION_INTERVAL = 1.0  # seconds of audio per transcription pass (lower = lower latency)

# --------------------------------------------------------------------------- #
# Shared state
# --------------------------------------------------------------------------- #
whisper_model = None
audio_buffer = bytearray()
buffer_lock = threading.Lock()

# Whisper configuration
WHISPER_MODEL_SIZE = "base.en"  # use "tiny.en" for lower latency / lower accuracy

is_running = False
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
            # int8 compute type = faster CPU inference with minimal accuracy loss
            whisper_model = WhisperModel(WHISPER_MODEL_SIZE, compute_type="int8")
        else:
            whisper_model = whisper.load_model(WHISPER_MODEL_SIZE)
        logger.info("Whisper model loaded.")


def _transcribe_audio(audio_np: np.ndarray) -> str:
    """Transcribe audio and return the text. Backend-agnostic."""
    if _WHISPER_BACKEND == "faster-whisper":
        segments, _info = whisper_model.transcribe(
            audio_np, beam_size=1, vad_filter=True
        )
        return "".join(segment.text for segment in segments).strip()

    transcription = whisper_model.transcribe(audio_np, fp16=False, beam_size=1)
    return transcription["text"].strip()


def _record_audio() -> None:
    """Continuously push microphone chunks into the shared audio buffer."""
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
                break  # stream closed / device unavailable
            with buffer_lock:
                audio_buffer.extend(data)
    finally:
        stream.stop_stream()
        stream.close()
        p.terminate()
        logger.info("Audio stream stopped.")


def _transcription_worker() -> None:
    """Grab audio chunks, transcribe them, analyse semantics, persist to DB."""
    global audio_buffer, is_running
    _load_whisper()
    logger.info("Transcription worker started.")
    try:
        while stop_event is not None and not stop_event.is_set():
            # Wait for the next transcription interval or a stop signal.
            if stop_event.wait(TRANSCRIPTION_INTERVAL):
                break

            with buffer_lock:
                if len(audio_buffer) == 0:
                    continue
                raw_bytes = bytes(audio_buffer)
                audio_buffer.clear()  # critical: don't re-transcribe old audio

            audio_np = (
                np.frombuffer(raw_bytes, dtype=np.int16).astype(np.float32) / 32768.0
            )
            if len(audio_np) < RATE * 0.5:  # need at least 0.5s of audio
                continue

            try:
                text = _transcribe_audio(audio_np)
            except Exception as exc:  # pragma: no cover - runtime audio issues
                logger.error("Transcription error: %s", exc)
                continue

            if text:
                html = highlight_html(text)
                add_subtitle(text, html)
                logger.info("Transcribed (%d chars): %s", len(text), text)
    finally:
        is_running = False
        logger.info("Transcription worker stopped.")


# --------------------------------------------------------------------------- #
# Lifecycle control
# --------------------------------------------------------------------------- #
def start_transcription() -> bool:
    """Start the recorder + transcription worker threads. Idempotent."""
    global is_running, stop_event, worker_thread, recorder_thread, audio_buffer

    if is_running:
        return False

    # Fresh state for this run.
    stop_event = threading.Event()
    is_running = True
    audio_buffer = bytearray()

    worker_thread = threading.Thread(target=_transcription_worker, daemon=True)
    recorder_thread = threading.Thread(target=_record_audio, daemon=True)
    worker_thread.start()
    recorder_thread.start()
    return True


def stop_transcription() -> bool:
    """Signal the background threads to stop. Returns True if something was running."""
    global is_running
    if not is_running:
        return False
    if stop_event is not None:
        stop_event.set()
    is_running = False
    return True


def transcription_status() -> dict:
    return {"running": is_running}


# --------------------------------------------------------------------------- #
# Flask routes
# --------------------------------------------------------------------------- #
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/status", methods=["GET"])
def api_status():
    return jsonify(transcription_status())


@app.route("/api/transcribe/start", methods=["POST"])
def api_start():
    started = start_transcription()
    return jsonify({"started": started, "running": is_running})


@app.route("/api/transcribe/stop", methods=["POST"])
def api_stop():
    stopped = stop_transcription()
    return jsonify({"stopped": stopped, "running": is_running})


@app.route("/api/transcriptions", methods=["GET"])
def api_transcriptions():
    """Poll for subtitles newer than `since` (id-based cursor)."""
    since_id = request.args.get("since", 0, type=int)
    limit = min(request.args.get("limit", 100, type=int), 500)
    rows = get_subtitles(since_id=since_id, limit=limit)
    return jsonify({"transcriptions": rows, "count": len(rows)})


@app.route("/api/transcriptions/<int:subtitle_id>", methods=["DELETE"])
def api_delete_subtitle(subtitle_id: int):
    deleted = delete_subtitle(subtitle_id)
    return jsonify({"deleted": deleted, "id": subtitle_id})


@app.route("/api/transcriptions", methods=["DELETE"])
def api_clear_subtitles():
    removed = clear_subtitles()
    return jsonify({"cleared": removed})


# --------------------------------------------------------------------------- #
# Entrypoint
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    init_db()
    # threaded=True lets the polling UI keep working while the worker thread runs.
    # use_reloader=False avoids starting the background transcription twice.
    app.run(host="127.0.0.1", port=5000, debug=True, threaded=True, use_reloader=False)
