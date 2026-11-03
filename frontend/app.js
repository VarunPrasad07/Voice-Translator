const $ = (id) => document.getElementById(id);
const audio = new Audio();
let ws;
let history = [];

const LANG_NATIVE = {
  "en": "English",
  "ta": "Tamil (தமிழ்)",
  "hi": "Hindi (हिन्दी)",
  "te": "Telugu (తెలుగు)",
  "ml": "Malayalam (മലയാളം)",
  "kn": "Kannada (ಕನ್ನಡ)"
};

function setServer(ok) {
  const el = $("server");
  el.querySelector(".pill-text").textContent = ok ? "Server connected" : "Server disconnected";
  el.className = "pill " + (ok ? "ok" : "bad");
}

function setDevice(ok) {
  const el = $("device");
  el.querySelector(".pill-text").textContent = ok ? "ESP32 connected" : "ESP32 not connected";
  el.className = "pill " + (ok ? "ok" : "bad");
}

function setStatus(msg, isError = false, canRetry = false) {
  const statusEl = $("status");
  const barEl = $("status-bar");
  const retryBtn = $("retry-btn");
  statusEl.textContent = msg;
  statusEl.className = "status" + (isError ? " error" : "");
  if (barEl) {
    barEl.classList.toggle("error-mode", isError);
  }
  if (retryBtn) {
    retryBtn.style.display = isError && canRetry ? "inline-flex" : "none";
  }
}

function stopAudio() {
  audio.pause();
  audio.currentTime = 0;
}

function play() {
  if (!audio.src) return;
  audio.play().catch(() => setStatus("Browser blocked auto-play. Press Play.", true));
}

// Custom Dropdown Component
function createCustomSelect(selectId, triggerId, dropdownId, wrapperId, onChange) {
  const select = $(selectId);
  const trigger = $(triggerId);
  const dropdown = $(dropdownId);
  const wrapper = $(wrapperId);
  const valueSpan = trigger.querySelector(".custom-select-value");

  function close() {
    wrapper.classList.remove("active");
    dropdown.classList.remove("open");
    trigger.setAttribute("aria-expanded", "false");
  }

  function open() {
    // Close other dropdowns
    document.querySelectorAll(".custom-select-wrapper.active").forEach((w) => {
      if (w !== wrapper) {
        w.classList.remove("active");
        w.querySelector(".custom-select-dropdown")?.classList.remove("open");
        w.querySelector(".custom-select-trigger")?.setAttribute("aria-expanded", "false");
      }
    });
    wrapper.classList.add("active");
    dropdown.classList.add("open");
    trigger.setAttribute("aria-expanded", "true");
  }

  trigger.onclick = (e) => {
    e.stopPropagation();
    if (dropdown.classList.contains("open")) {
      close();
    } else {
      open();
    }
  };

  function updateValue(val) {
    select.value = val;
    const text = LANG_NATIVE[val] || (select.querySelector(`option[value="${val}"]`)?.textContent) || val;
    valueSpan.textContent = text;
    dropdown.querySelectorAll(".custom-option").forEach((opt) => {
      const isSelected = opt.dataset.value === val;
      opt.classList.toggle("selected", isSelected);
      opt.setAttribute("aria-selected", isSelected ? "true" : "false");
    });
  }

  function renderOptions(optionsList, selectedValue) {
    dropdown.innerHTML = "";
    optionsList.forEach(({ code, label }) => {
      const opt = document.createElement("div");
      opt.className = "custom-option" + (code === selectedValue ? " selected" : "");
      opt.dataset.value = code;
      opt.setAttribute("role", "option");
      opt.setAttribute("aria-selected", code === selectedValue ? "true" : "false");

      const span = document.createElement("span");
      span.textContent = label;

      const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      svg.setAttribute("class", "check-icon");
      svg.setAttribute("viewBox", "0 0 20 20");
      svg.setAttribute("fill", "currentColor");
      const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
      path.setAttribute("fill-rule", "evenodd");
      path.setAttribute("d", "M16.704 4.153a.75.75 0 01.143 1.052l-8 10.5a.75.75 0 01-1.127.075l-4.5-4.5a.75.75 0 011.06-1.06l3.894 3.893 7.48-9.817a.75.75 0 011.05-.143z");
      path.setAttribute("clip-rule", "evenodd");
      svg.appendChild(path);

      opt.append(span, svg);

      opt.onclick = (e) => {
        e.stopPropagation();
        close();
        if (select.value !== code) {
          updateValue(code);
          if (onChange) onChange(code);
        }
      };

      dropdown.appendChild(opt);
    });
    updateValue(selectedValue);
  }

  return { renderOptions, updateValue, close };
}

// Global click & keyboard handlers to dismiss dropdowns
document.addEventListener("click", (e) => {
  if (!e.target.closest(".custom-select-wrapper")) {
    document.querySelectorAll(".custom-select-wrapper.active").forEach((w) => {
      w.classList.remove("active");
      w.querySelector(".custom-select-dropdown")?.classList.remove("open");
      w.querySelector(".custom-select-trigger")?.setAttribute("aria-expanded", "false");
    });
  }
});

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    document.querySelectorAll(".custom-select-wrapper.active").forEach((w) => {
      w.classList.remove("active");
      w.querySelector(".custom-select-dropdown")?.classList.remove("open");
      w.querySelector(".custom-select-trigger")?.setAttribute("aria-expanded", "false");
    });
  }
});

const targetSelect = createCustomSelect("target", "target-trigger", "target-dropdown", "target-wrapper", () => saveSettings());

function updateBadges(targetVal) {
  const tgtBadge = $("target-lang-badge");
  if (tgtBadge) tgtBadge.textContent = LANG_NATIVE[targetVal] || targetVal;
}

function fillLanguages(target, targetLangs) {
  // The backend owns the menu order and the source language is fixed.
  const targetOpts = Object.keys(targetLangs).map((code) => ({
    code,
    label: LANG_NATIVE[code] || targetLangs[code] || code,
  }));

  if ($("target").options.length === 0) {
    for (const code of Object.keys(targetLangs)) {
      $("target").add(new Option(LANG_NATIVE[code] || targetLangs[code], code));
    }
  }

  $("target").value = target;

  targetSelect.renderOptions(targetOpts, target);
  updateBadges(target);
}

function renderHistory() {
  const ul = $("history");
  const countEl = $("history-count");
  if (countEl) countEl.textContent = history.length ? `${history.length} item${history.length > 1 ? "s" : ""}` : "0 items";

  ul.innerHTML = "";
  if (!history.length) {
    ul.innerHTML = '<li class="empty">No translations yet.</li>';
    return;
  }
  for (const h of history) {
    const li = document.createElement("li");
    const meta = document.createElement("div");
    meta.className = "meta";
    const srcName = LANG_NATIVE[h.language] || h.language;
    const tgtName = LANG_NATIVE[h.target] || h.target;
    meta.textContent = `${h.time} · ${srcName} → ${tgtName}`;
    const o = document.createElement("div");
    o.className = "orig";
    o.textContent = h.original;
    const t = document.createElement("div");
    t.className = "trans";
    t.textContent = h.translated;
    li.append(meta, o, t);
    ul.append(li);
  }
}

function showResult(m) {
  $("original").textContent = m.original;
  $("translated").textContent = m.translated;
  stopAudio();
  audio.src = m.audio_url;
  const i = history.findIndex((h) => h.id === m.id);
  if (i >= 0) history[i] = m; else history.unshift(m);
  renderHistory();
  setStatus("Done.");
  if ($("autoplay").checked) play();
}

function handle(m) {
  switch (m.type) {
    case "hello":
      fillLanguages(m.target, m.target_langs || {});
      setDevice(m.device_connected);
      break;
    case "status":
      setDevice(m.device_connected);
      break;
    case "settings":
      $("target").value = m.target;
      targetSelect.updateValue(m.target);
      updateBadges(m.target);
      break;
    case "processing":
      setStatus(m.stage === "transcribing" ? "Recognizing speech…" : "Translating…");
      break;
    case "silence":
      setStatus("No speech detected.");
      break;
    case "transcript":
      $("original").textContent = m.original;
      $("translated").textContent = "…";
      stopAudio();
      break;
    case "result":
      showResult(m);
      break;
    case "error":
      setStatus(m.message, true, m.can_retry !== false);
      break;
  }
}

function connect() {
  ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  ws.onopen = () => setServer(true);
  ws.onclose = () => {
    setServer(false);
    setDevice(false);
    setTimeout(connect, 2000);
  };
  ws.onmessage = (e) => handle(JSON.parse(e.data));
}

async function saveSettings() {
  stopAudio();
  try {
    const r = await fetch("/api/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ target: $("target").value }),
    });
    if (!r.ok) throw new Error((await r.json()).detail || r.statusText);
    const saved = await r.json();
    updateBadges(saved.target);
  } catch (e) {
    setStatus("Could not change language: " + e.message, true);
  }
}

$("play").onclick = play;
$("pause").onclick = () => audio.pause();
$("stop").onclick = stopAudio;
$("replay").onclick = () => {
  audio.currentTime = 0;
  play();
};

const retryBtn = $("retry-btn");
if (retryBtn) {
  retryBtn.onclick = async () => {
    setStatus("Retrying translation…");
    try {
      const r = await fetch("/api/retry", { method: "POST" });
      if (!r.ok) throw new Error((await r.json()).detail || r.statusText);
    } catch (err) {
      setStatus("Retry failed: " + err.message, true, true);
    }
  };
}

$("file").onchange = async (e) => {
  const f = e.target.files[0];
  if (!f) return;
  setStatus("Uploading…");
  try {
    const r = await fetch("/api/audio", {
      method: "POST",
      headers: { "Content-Type": f.type || "audio/wav", "X-Device-Id": "browser-test" },
      body: f,
    });
    if (!r.ok) throw new Error((await r.json()).detail || r.statusText);
  } catch (err) {
    setStatus("Upload failed: " + err.message, true);
  }
  e.target.value = "";
};

connect();
