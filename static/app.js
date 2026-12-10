// LiveTranscribe frontend
(function () {
  const STATUS_DOT = document.getElementById("status-dot");
  const STATUS_TEXT = document.getElementById("status-text");
  const BTN_START = document.getElementById("btn-start");
  const BTN_STOP = document.getElementById("btn-stop");
  const BTN_PREV = document.getElementById("btn-prev");
  const LIVE_LIST = document.getElementById("transcript-list");
  const LIVE_COUNT = document.getElementById("live-count");
  const SESSION_NOTE = document.getElementById("session-note");

  // Modal (smaller window for previous sessions)
  const MODAL = document.getElementById("prev-modal");
  const MODAL_CLOSE = document.getElementById("modal-close");
  const SESSION_LIST = document.getElementById("session-list");
  const SESSION_VIEW = document.getElementById("session-view");
  const SESSION_VIEW_TITLE = document.getElementById("session-view-title");
  const SESSION_SUBTITLES = document.getElementById("session-subtitles");
  const CLOSE_SESSION_VIEW = document.getElementById("close-session-view");
  const PREV_COUNT = document.getElementById("prev-count");

  let lastLiveId = null; // track last live subtitle id to avoid duplicates

  // ------------------------------------------------------------------ #
  // Helpers
  // ------------------------------------------------------------------ #
  function setStatus(running) {
    if (running) {
      STATUS_DOT.className = "status-dot running";
      STATUS_TEXT.textContent = "Transcribing (live, unsaved)";
      BTN_START.disabled = true;
      BTN_STOP.disabled = false;
      SESSION_NOTE.textContent = "Recording — subtitles stream live and are held in memory.";
    } else {
      STATUS_DOT.className = "status-dot stopped";
      STATUS_TEXT.textContent = "Stopped";
      BTN_START.disabled = false;
      BTN_STOP.disabled = true;
      SESSION_NOTE.textContent = "Subtitles are saved to the database only when you press Stop.";
    }
  }

  function formatTime(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    return d.toLocaleString(undefined, {
      month: "short", day: "numeric",
      hour: "2-digit", minute: "2-digit",
    });
  }

  function createCard(row, isLive) {
    const card = document.createElement("div");
    card.className = "card" + (isLive ? " new" : "");
    card.dataset.id = row.id;

    const deleteHtml = isLive
      ? `<button class="btn-delete" aria-label="Delete subtitle" type="button">&#10006;</button>`
      : "";

    card.innerHTML = `
      ${deleteHtml}
      <div class="card-meta">
        <span class="card-time">${formatTime(row.created_at)}</span>
        <span class="card-id">#${row.id}</span>
      </div>
      <p class="card-text">${row.highlighted_html}</p>
    `;

    const btnDel = card.querySelector(".btn-delete");
    if (btnDel) {
      btnDel.addEventListener("click", () => {
        if (isLive) {
          card.style.opacity = "0";
          card.style.transform = "translateY(-6px)";
          setTimeout(() => card.remove(), 200);
          if (!LIVE_LIST.children.length) {
            LIVE_LIST.insertAdjacentHTML(
              "beforeend",
              '<div class="empty">Press Start to see live subtitles here.</div>'
            );
          }
        }
      });
    }

    setTimeout(() => card.classList.remove("new"), 400);
    return card;
  }

  function prependLiveCard(row) {
    const empty = LIVE_LIST.querySelector(".empty");
    if (empty) empty.remove();
    LIVE_LIST.prepend(createCard(row, true));
  }

  function renderLiveList(subtitles) {
    // Full replace is simplest; subtitles arrive newest-first from polling
    // but we want oldest-first in the list, so reverse before rendering.
    LIVE_LIST.innerHTML = "";
    const ordered = [...subtitles].reverse();
    ordered.forEach((row) => {
      LIVE_LIST.appendChild(createCard(row, true));
    });
    lastLiveId = subtitles.length ? subtitles[subtitles.length - 1].id : null;
    LIVE_COUNT.textContent = subtitles.length;
  }

  function appendLiveCard(row) {
    const empty = LIVE_LIST.querySelector(".empty");
    if (empty) empty.remove();
    LIVE_LIST.appendChild(createCard(row, true));
    LIVE_COUNT.textContent = parseInt(LIVE_COUNT.textContent || "0", 10) + 1;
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
        // Stream new live subtitles as they arrive
        const subs = data.subtitles || [];
        if (subs.length && lastLiveId !== subs[subs.length - 1]?.id) {
          renderLiveList(subs);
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
          '<div class="empty">No previous sessions yet.</div>'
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
      SESSION_SUBTITLES.innerHTML = "";
      if (!subs.length) {
        SESSION_SUBTITLES.insertAdjacentHTML(
          "beforeend",
          '<div class="empty">No subtitles in this session.</div>'
        );
      } else {
        subs.forEach((row) => {
          SESSION_SUBTITLES.appendChild(createCard(row, false));
        });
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
      await fetchJson("/api/session/start", { method: "POST" });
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
