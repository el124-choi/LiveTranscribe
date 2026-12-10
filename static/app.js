// LiveTranscribe frontend
(function () {
  const STATUS_DOT = document.getElementById("status-dot");
  const STATUS_TEXT = document.getElementById("status-text");
  const BTN_START = document.getElementById("btn-start");
  const BTN_STOP = document.getElementById("btn-stop");
  const BTN_PREV = document.getElementById("btn-prev");
  const LIVE_BOX = document.getElementById("transcript-box");
  const LIVE_COUNT = document.getElementById("live-count");
  const SESSION_NOTE = document.getElementById("session-note");

  // Modal (smaller window for previous sessions)
  const MODAL = document.getElementById("prev-modal");
  const MODAL_CLOSE = document.getElementById("modal-close");
  const SESSION_LIST = document.getElementById("session-list");
  const SESSION_VIEW = document.getElementById("session-view");
  const SESSION_VIEW_TITLE = document.getElementById("session-view-title");
  const SESSION_SUBTITLES_BOX = document.getElementById("session-subtitles-box");
  const CLOSE_SESSION_VIEW = document.getElementById("close-session-view");
  const PREV_COUNT = document.getElementById("prev-count");

  let lastLiveId = null; // track last live subtitle id to avoid duplicates

  // ------------------------------------------------------------------ #
  // Helpers
  // ------------------------------------------------------------------ #
  function setStatus(running) {
    if (running) {
      STATUS_DOT.className = "status-dot running";
      STATUS_TEXT.textContent = "Transcribing live";
      BTN_START.disabled = true;
      BTN_STOP.disabled = false;
      SESSION_NOTE.textContent = "Recording — subtitles stream live and are held in memory.";
    } else {
      STATUS_DOT.className = "status-dot stopped";
      STATUS_TEXT.textContent = "Stopped";
      BTN_START.disabled = false;
      BTN_STOP.disabled = true;
      SESSION_NOTE.textContent = "Saved locally when you choose Stop & save.";
    }
  }

  function formatTime(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    return d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
  }

  function chunkHtml(row) {
    return `
      <div class="transcript-chunk">
        <div class="chunk-time">${formatTime(row.created_at)}</div>
        <p class="chunk-text">${row.highlighted_html}</p>
      </div>
    `;
  }

  function renderLiveBox(subtitles) {
    // Oldest first; append each chunk into the single live box
    const ordered = [...subtitles];
    LIVE_BOX.innerHTML = ordered.map(chunkHtml).join("");
    lastLiveId = subtitles.length ? subtitles[subtitles.length - 1].id : null;
    LIVE_COUNT.textContent = subtitles.length;
    LIVE_COUNT.setAttribute("aria-label", `${subtitles.length} transcript entries`);
    scrollToBottom(LIVE_BOX);
  }

  function appendLiveChunk(row) {
    const empty = LIVE_BOX.querySelector(".empty");
    if (empty) empty.remove();
    LIVE_BOX.insertAdjacentHTML("beforeend", chunkHtml(row));
    lastLiveId = row.id;
    LIVE_COUNT.textContent = parseInt(LIVE_COUNT.textContent || "0", 10) + 1;
    LIVE_COUNT.setAttribute("aria-label", `${LIVE_COUNT.textContent} transcript entries`);
    scrollToBottom(LIVE_BOX);
  }

  function scrollToBottom(el) {
    el.scrollTop = el.scrollHeight;
  }

  // ------------------------------------------------------------------ #
  // API
  // ------------------------------------------------------------------ #
  async function fetchJson(path, options = {}) {
    const res = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      ...options,
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return res.json();
  }

  async function loadStatus() {
    try {
      const data = await fetchJson("/api/session/status");
      setStatus(!!data.running);
      if (data.running) {
        // Stream new live subtitles as they arrive; always keep the latest
        // transcription in view.
        const subs = data.subtitles || [];
        if (subs.length && lastLiveId !== subs[subs.length - 1]?.id) {
          renderLiveBox(subs);
        } else if (subs.length) {
          // No new chunks, but ensure the live box is still at the bottom
          scrollToBottom(LIVE_BOX);
        }
      }
    } catch (err) {
      console.warn("status poll failed", err);
    }
  }

  async function loadPreviousSessions() {
    try {
      const data = await fetchJson("/api/sessions");
      const sessions = data.sessions || [];
      SESSION_LIST.innerHTML = "";
      PREV_COUNT.textContent = sessions.length;
      if (!sessions.length) {
        SESSION_LIST.insertAdjacentHTML(
          "beforeend",
          '<div class="empty-state compact"><p>No saved sessions yet.</p></div>'
        );
        return;
      }
      sessions.forEach((s) => {
        const item = document.createElement("div");
        item.className = "card";
        item.style.cursor = "pointer";
        item.innerHTML = `
          <div class="card-meta">
            <span class="card-time">${formatTime(s.started_at)}</span>
            <span class="card-id">#${s.id}</span>
          </div>
          <p class="card-text" style="white-space:normal; color:var(--muted);">
            ${s.subtitle_count} subtitle${s.subtitle_count !== 1 ? "s" : ""}
            ${s.ended_at ? `· ended ${formatTime(s.ended_at)}` : ""}
          </p>
        `;
        item.addEventListener("click", () => loadSessionSubtitles(s.id, s.started_at));
        SESSION_LIST.appendChild(item);
      });
    } catch (err) {
      console.warn("sessions load failed", err);
    }
  }

  async function loadSessionSubtitles(sessionId, startedAt) {
    try {
      const data = await fetchJson(`/api/sessions/${sessionId}/subtitles`);
      const subs = data.subtitles || [];
      SESSION_VIEW_TITLE.textContent = `Session #${sessionId} — started ${formatTime(startedAt)}`;
      SESSION_SUBTITLES_BOX.innerHTML = "";
      if (!subs.length) {
        SESSION_SUBTITLES_BOX.insertAdjacentHTML(
          "beforeend",
          '<div class="empty-state compact"><p>No subtitles in this session.</p></div>'
        );
      } else {
        SESSION_SUBTITLES_BOX.insertAdjacentHTML(
          "beforeend",
          subs.map(chunkHtml).join("")
        );
      }
      SESSION_LIST.classList.add("hidden");
      SESSION_VIEW.classList.remove("hidden");
    } catch (err) {
      console.warn("session subtitles load failed", err);
      alert("Could not load session subtitles.");
    }
  }

  async function startTranscription() {
    try {
      const data = await fetchJson("/api/session/start", { method: "POST" });
      if (data.started) {
        lastLiveId = null;
        LIVE_COUNT.textContent = "0";
        LIVE_COUNT.setAttribute("aria-label", "0 transcript entries");
        LIVE_BOX.innerHTML = `
          <div class="empty-state">
            <span class="empty-icon" aria-hidden="true">⌁</span>
            <p>Listening for speech</p>
            <span>Your subtitles will appear here.</span>
          </div>`;
      }
      loadStatus();
    } catch (err) {
      console.error("start failed", err);
      alert("Failed to start transcription.");
    }
  }

  async function stopTranscription() {
    if (!confirm("Stop transcription and save this session's subtitles to the database?")) return;
    try {
      const data = await fetchJson("/api/session/stop", { method: "POST" });
      loadStatus();
      if (data.saved) {
        alert(`Saved ${data.saved} subtitle${data.saved !== 1 ? "s" : ""} to the database.`);
      }
    } catch (err) {
      console.error("stop failed", err);
      alert("Failed to stop transcription.");
    }
  }

  // ------------------------------------------------------------------ #
  // Wiring
  // ------------------------------------------------------------------ #
  BTN_START.addEventListener("click", startTranscription);
  BTN_STOP.addEventListener("click", stopTranscription);

  BTN_PREV.addEventListener("click", () => {
    SESSION_VIEW.classList.add("hidden");
    SESSION_LIST.classList.remove("hidden");
    loadPreviousSessions();
    MODAL.showModal();
  });

  MODAL_CLOSE.addEventListener("click", () => MODAL.close());
  CLOSE_SESSION_VIEW.addEventListener("click", () => {
    SESSION_VIEW.classList.add("hidden");
    SESSION_LIST.classList.remove("hidden");
  });
  // Click backdrop to close
  MODAL.addEventListener("click", (e) => {
    if (e.target === MODAL) MODAL.close();
  });

  // Initial load
  loadStatus();

  // Live polling loop — subtitles stream in as soon as they are transcribed
  setInterval(() => {
    loadStatus();
  }, 500);
})();
