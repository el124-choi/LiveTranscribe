// LiveTranscribe frontend
(function () {
  const STATUS_DOT = document.getElementById("status-dot");
  const STATUS_TEXT = document.getElementById("status-text");
  const BTN_START = document.getElementById("btn-start");
  const BTN_STOP = document.getElementById("btn-stop");
  const BTN_CLEAR = document.getElementById("btn-clear");
  const LIVE_LIST = document.getElementById("transcript-list");
  const ARCHIVE_LIST = document.getElementById("archive-list");
  const LIVE_COUNT = document.getElementById("live-count");
  const ARCHIVE_COUNT = document.getElementById("archive-count");

  let lastId = 0; // id cursor for polling
  let totalCount = 0;
  let polling = false;

  // ------------------------------------------------------------------ #
  // Helpers
  // ------------------------------------------------------------------ #
  function setStatus(running) {
    if (running) {
      STATUS_DOT.className = "status-dot running";
      STATUS_TEXT.textContent = "Transcribing";
      BTN_START.disabled = true;
      BTN_STOP.disabled = false;
    } else {
      STATUS_DOT.className = "status-dot stopped";
      STATUS_TEXT.textContent = "Stopped";
      BTN_START.disabled = false;
      BTN_STOP.disabled = true;
    }
  }

  function setCounts(n) {
    totalCount = n;
    LIVE_COUNT.textContent = n;
    ARCHIVE_COUNT.textContent = n;
  }

  function removeEmpty(listEl) {
    const empty = listEl.querySelector(".empty");
    if (empty) empty.remove();
  }

  function createCard(row) {
    const card = document.createElement("div");
    card.className = "card new";
    card.dataset.id = row.id;

    card.innerHTML = `
      <button class="btn-delete" aria-label="Delete subtitle" type="button">&#10006;</button>
      <div class="card-meta">
        <span class="card-time">${formatTime(row.created_at)}</span>
        <span class="card-id">#${row.id}</span>
      </div>
      <p class="card-text">${row.highlighted_html}</p>
    `;

    card.querySelector(".btn-delete").addEventListener("click", () => {
      deleteSubtitle(row.id, card);
    });

    // Drop the "new" animation class after it plays once.
    setTimeout(() => card.classList.remove("new"), 400);
    return card;
  }

  function prependCard(listEl, row) {
    removeEmpty(listEl);
    listEl.prepend(createCard(row));
  }

  function formatTime(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    return d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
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
      const data = await fetchJson("/api/status");
      setStatus(!!data.running);
    } catch (err) {
      console.warn("status poll failed", err);
    }
  }

  async function pollTranscriptions() {
    if (polling) return;
    polling = true;
    try {
      const data = await fetchJson(`/api/transcriptions?since=${lastId}`);
      const rows = data.transcriptions || [];
      if (rows.length) {
        // Rows come newest-first; prepend each so newest stays on top.
        rows.reverse().forEach((row) => {
          prependCard(LIVE_LIST, row);
          prependCard(ARCHIVE_LIST, row);
          lastId = Math.max(lastId, row.id);
        });
        setCounts(totalCount + rows.length);
      }
    } catch (err) {
      console.warn("transcription poll failed", err);
    } finally {
      polling = false;
    }
  }

  async function deleteSubtitle(id, cardEl) {
    try {
      const data = await fetchJson(`/api/transcriptions/${id}`, {
        method: "DELETE",
      });
      if (data.deleted) {
        cardEl.style.opacity = "0";
        cardEl.style.transform = "translateY(-6px)";
        setTimeout(() => {
          cardEl.remove();
          if (!LIVE_LIST.children.length) {
            LIVE_LIST.insertAdjacentHTML(
              "beforeend",
              '<div class="empty">No live subtitles yet.</div>'
            );
          }
          if (!ARCHIVE_LIST.children.length) {
            ARCHIVE_LIST.insertAdjacentHTML(
              "beforeend",
              '<div class="empty">No saved subtitles yet.</div>'
            );
          }
        }, 200);
      } else {
        alert("Could not delete that subtitle.");
      }
    } catch (err) {
      console.error("delete failed", err);
      alert("Delete failed.");
    }
  }

  async function clearAll() {
    if (!confirm("Delete all saved subtitles? This cannot be undone.")) return;
    try {
      await fetchJson("/api/transcriptions", { method: "DELETE" });
      LIVE_LIST.innerHTML = '<div class="empty">No live subtitles yet.</div>';
      ARCHIVE_LIST.innerHTML = '<div class="empty">No saved subtitles yet.</div>';
      lastId = 0;
      setCounts(0);
    } catch (err) {
      console.error("clear failed", err);
      alert("Clear failed.");
    }
  }

  async function startTranscription() {
    try {
      await fetchJson("/api/transcribe/start", { method: "POST" });
      loadStatus();
    } catch (err) {
      console.error("start failed", err);
      alert("Failed to start transcription.");
    }
  }

  async function stopTranscription() {
    try {
      await fetchJson("/api/transcribe/stop", { method: "POST" });
      loadStatus();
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
  BTN_CLEAR.addEventListener("click", clearAll);

  // Initial load: status + most recent subtitles (since=0).
  loadStatus();
  pollTranscriptions().then(() => setCounts(totalCount));

  // Live polling loop. 500ms keeps UI latency low without hammering the server.
  setInterval(() => {
    loadStatus();
    pollTranscriptions();
  }, 500);
})();
