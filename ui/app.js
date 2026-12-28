/* Phis · frontend pywebview — Vanilla JS (tema Gemini/blue-slate) */
"use strict";

const $ = (id) => document.getElementById(id);
const state = {
  api: null,
  settings: {},
  running: false,
  ready: false,
  micEnabled: true,
  chatSession: false,
  models: [],
  model: "",
  deviceLabels: ["Predefinito Windows"],
  deviceKeys: { "Predefinito Windows": "default" },
  savedDeviceKey: "default",
  streamOpen: false,
  streamBubble: null,
  typingEl: null,
  chatNearBottom: true,
  logNearBottom: true,
  micTestBusy: false,
  calBusy: false,
  owner: "",
  ownerName: "",
  ownerOk: false,
  contextLimit: 4096,
  promptOverhead: 0,
  realPromptTokens: null,
  ctxDismissed: false,
  sending: false,
  awaitingTurn: false,
  turnId: null,
  confirmation: null,
  homeTab: "chat",
  discardTurn: null,
  settingsSnapshot: null,
  screenPreviewToken: null,
  pickerAttached: false,
};
let pendingTurnTimer = null;

/* ================= toast ================= */
let toastTimer = null;
function showToast(text, kind = "") {
  const el = $("toast");
  el.textContent = text;
  el.className = "toast" + (kind ? " " + kind : "");
  requestAnimationFrame(() => el.classList.add("show"));
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 3000);
}

/* ================= navigazione ================= */
function initNav() {
  const indicator = $("navIndicator");
  const move = (btn) => {
    indicator.style.transform = `translateY(${btn.offsetTop}px)`;
    indicator.style.height = `${btn.offsetHeight}px`;
  };
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (btn.dataset.tab !== "settings" && state.settingsSnapshot &&
          $("setMotion").checked !== !!state.settings.reduce_motion) {
        $("setMotion").checked = !!state.settings.reduce_motion;
        document.body.classList.toggle("reduce-motion", $("setMotion").checked);
        if (state.api) state.api.preview_motion($("setMotion").checked);
        markSettingsDirty();
      }
      document.querySelectorAll(".nav-item").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      ["home", "settings", "info", "memory"].forEach((p) => $("page-" + p).classList.toggle("active", p === btn.dataset.tab));
      move(btn);
      if (btn.dataset.tab === "memory") loadMemory();
    });
  });
  move(document.querySelector(".nav-item.active"));
}

function initHomeTabs() {
  const move = btn => {
    const indicator = $("homeIndicator");
    indicator.style.transform = `translate(${btn.offsetLeft}px, ${btn.offsetTop}px)`;
    indicator.style.width = `${btn.offsetWidth}px`;
    indicator.style.height = `${btn.offsetHeight}px`;
  };
  move(document.querySelector(".home-tab.active"));
  window.addEventListener("resize", () => move(document.querySelector(".home-tab.active")));
  document.querySelectorAll(".home-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      const tab = btn.dataset.hometab;
      move(btn);
      state.homeTab = tab;
      document.querySelectorAll(".home-tab").forEach((b) => b.classList.toggle("active", b === btn));
      $("chatMessages").hidden = tab !== "chat";
      $("logPanel").hidden = tab !== "log";
      $("inputDock").hidden = tab !== "chat";
      $("ctxWarn").hidden = tab !== "chat" || state.ctxPct < 85 || state.ctxDismissed;
      $("tokenBadge").hidden = tab !== "chat";
      $("btnChatBottom").hidden = tab !== "chat" || state.chatNearBottom;
      $("statusMetrics").style.display = tab === "chat" ? "" : "none";
    });
  });
}

/* ================= chat ================= */
function isNearBottom() {
  const el = $("chatMessages");
  return el.scrollHeight - el.scrollTop - el.clientHeight < 120;
}
function scrollToBottom(force = false, immediate = false) {
  const el = $("chatMessages");
  if (force || state.chatNearBottom || isNearBottom()) {
    const reduced = document.body.classList.contains("reduce-motion") || window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    el.scrollTo({ top: el.scrollHeight, behavior: reduced || immediate ? "auto" : "smooth" });
    state.chatNearBottom = true;
  }
}
function maybeScroll(role) {
  if (role === "user" || state.chatNearBottom) scrollToBottom();
}

function getTimeNow() {
  return new Date().toLocaleTimeString("it-IT", { hour: "2-digit", minute: "2-digit" });
}

function clearChat() {
  $("chatMessages").innerHTML = "";
  state.streamOpen = false;
  state.streamBubble = null;
  state.typingEl = null;
  state.ctxDismissed = false;
  state.realPromptTokens = null;
  updateTokenEstimate();
  renderEmptyChat();
}

function renderEmptyChat() {
  const list = $("chatMessages");
  if (list.querySelector(".msg-row, .empty-chat")) return;
  const box = document.createElement("div"); box.className = "empty-chat";
  const title = document.createElement("strong"); title.textContent = "Come posso aiutarti?"; box.appendChild(title);
  ["Che ore sono?", "Spiegami la differenza tra RAM e disco", "Apri il blocco note"].forEach(text => {
    const b = document.createElement("button"); b.type = "button"; b.textContent = text;
    b.addEventListener("click", () => { $("chatInput").value = text; $("chatInput").focus(); resizeChatInput(); });
    box.appendChild(b);
  });
  list.appendChild(box);
}

/* ---- stima token di contesto (overhead + ultimi N messaggi, ~4 char/token) ---- */
function historyLimit() {
  return state.settings.response_mode === "fast" ? 6 : 8;
}
function updateTokenEstimate() {
  const badge = $("tokenBadge");
  if (!badge) return;
  const rows = [...$("chatMessages").querySelectorAll(".msg-row.user, .msg-row.assistant")];
  const recent = rows.slice(-historyLimit());
  let chars = 0;
  recent.forEach((row) => {
    const bubble = row.querySelector(".msg-bubble");
    if (bubble) chars += bubble.textContent.length;
  });
  const real = typeof state.realPromptTokens === "number";
  const tokens = real ? state.realPromptTokens
                      : (state.promptOverhead || 0) + Math.ceil(chars / 4) + recent.length * 4;
  const limit = state.contextLimit || 4096;
  const pct = Math.min(999, Math.round((tokens / limit) * 100));
  state.ctxPct = pct;
  badge.hidden = state.homeTab === "log";
  badge.className = "token-badge " + (pct >= 85 ? "crit" : pct >= 70 ? "warn" : "ok");
  $("tokenLabel").innerHTML =
    `${real ? "" : "~"}${tokens.toLocaleString("it-IT")} / ${limit.toLocaleString("it-IT")} <span class="token-pct">${pct}%</span>`;
  $("tokenFill").style.width = Math.min(100, pct) + "%";
  const warn = $("ctxWarn");
  if (pct >= 85 && !state.ctxDismissed && state.homeTab !== "log") {
    warn.hidden = false;
    $("ctxWarnPct").textContent = pct;
  } else {
    warn.hidden = true;
    if (pct < 85) state.ctxDismissed = false;
  }
}

function addMsg(role, text) {
  const empty = document.querySelector(".empty-chat"); if (empty) empty.remove();
  removeTyping();
  const list = $("chatMessages");
  const row = document.createElement("div");
  row.className = `msg-row ${role}`;
  const meta = document.createElement("div");
  meta.className = "msg-meta";
  meta.textContent = `${role === "user" ? "TU" : role === "system" ? "SISTEMA" : "PHIS"} • ${getTimeNow()}`;
  const bubble = document.createElement("div");
  bubble.className = "msg-bubble";
  bubble.textContent = text;
  row.appendChild(meta);
  row.appendChild(bubble);
  list.appendChild(row);
  if (role === "assistant") state.streamBubble = bubble;
  if (role === "assistant" && text) formatAnswer(bubble, text);
  return row;
}

async function copyText(text) {
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) await navigator.clipboard.writeText(text);
    else {
      const field = document.createElement("textarea"); field.value = text;
      field.style.position = "fixed"; field.style.opacity = "0"; document.body.appendChild(field);
      field.select(); const ok = document.execCommand("copy"); field.remove();
      if (!ok) throw new Error("Copia non disponibile");
    }
    showToast("Testo copiato");
  } catch (_) { showToast("Copia non riuscita", "err"); }
}
function formatAnswer(bubble, text) {
  window.PhisFormat.render(bubble, text, copyText);
  const btn = document.createElement("button"); btn.type = "button";
  btn.className = "copy-answer"; btn.textContent = "Copia risposta";
  btn.addEventListener("click", () => copyText(text)); bubble.appendChild(btn);
}
function finalizeStream(bubble, text) {
  const before = bubble.getBoundingClientRect().height;
  bubble.classList.remove("streaming");
  formatAnswer(bubble, text);
  const after = bubble.getBoundingClientRect().height;
  const reduced = document.body.classList.contains("reduce-motion") ||
    window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (!reduced && before && after && Math.abs(before - after) > 2 && bubble.animate) {
    bubble.animate([{ height: before + "px", overflow: "hidden" },
      { height: after + "px", overflow: "hidden" }], { duration: 180, easing: "ease-out" });
  }
}

function showTyping() {
  if (state.typingEl || state.streamOpen) return;
  const list = $("chatMessages");
  const row = document.createElement("div");
  row.className = "msg-row assistant";
  row.innerHTML = `
    <div class="msg-meta">PHIS • ${getTimeNow()}</div>
    <div class="msg-bubble"><div class="typing-dots"><span></span><span></span><span></span></div></div>`;
  list.appendChild(row);
  state.typingEl = row;
  scrollToBottom();
}
function removeTyping() {
  if (state.typingEl) { state.typingEl.remove(); state.typingEl = null; }
}

function chatDelta(delta) {
  removeTyping();
  if (!state.streamOpen || !state.streamBubble) {
    addMsg("assistant", "");
    state.streamOpen = true;
  }
  state.streamBubble.classList.add("streaming");
  state.streamBubble.appendChild(document.createTextNode(delta));
  if (state.chatNearBottom) scrollToBottom(false, true);
  if (!tokenFrame) tokenFrame = requestAnimationFrame(() => { tokenFrame = 0; updateTokenEstimate(); });
}
let tokenFrame = 0;
function chatReset() {
  clearChat();
}
function chatMessage(role, text) {
  removeTyping();
  if (role === "assistant" && state.streamOpen) {
    if (state.streamBubble) {
      finalizeStream(state.streamBubble, text);
    }
    state.streamOpen = false;
    state.streamBubble = null;
  } else {
    addMsg(role, text);
  }
  maybeScroll(role);
  updateTokenEstimate();
}

function appendLog(text) {
  const el = $("logPanel");
  if (!el) return;
  el.appendChild(document.createTextNode(text));
  logChars += text.length;
  if (logChars > 400000) { el.textContent = el.textContent.slice(-300000); logChars = el.textContent.length; }
  if (state.logNearBottom) el.scrollTop = el.scrollHeight;
}
let logChars = 0;

/* ================= stato / UI ================= */
const ORB_COLORS = new Set(["green", "blue", "amber", "red", "accent", "muted"]);
function setStatus(title, detail, color, key = "") {
  $("statusTitle").textContent = title;
  $("statusSubtitle").textContent = detail;
  const orb = $("statusOrb");
  orb.className = "status-orb" + (ORB_COLORS.has(color) && color !== "muted" ? " " + color : "");
  if (["ready", "voice", "processing", "executing", "speaking", "confirmation"].includes(key)) orb.classList.add("orb-" + key);
  state.lastColor = color || "muted";
}
function setRunning(running) {
  state.running = running;
  const btn = $("micBtn");
  btn.classList.toggle("listening", running);
  $("micBtnLabel").textContent = running ? "Ferma ascolto" : "Avvia ascolto";
  $("btnMicTest").disabled = running || state.micTestBusy || state.calBusy;
  $("btnCalibrate").disabled = running || state.calBusy || state.micTestBusy;
}
function setSidebarMic(enabled, busy) {
  const dot = $("sidebarMicDot");
  const txt = $("sidebarMicText");
  if (busy) { dot.className = "dot-mini warn"; txt.textContent = "Avvio…"; return; }
  if (enabled) { dot.className = "dot-mini"; txt.textContent = state.running ? "In ascolto" : "Mic pronto"; }
  else { dot.className = "dot-mini off"; txt.textContent = "Solo chat"; }
}
function setFooter(f) {
  if (!f) return;
  const parts = [`MIC ${f.mic}`, `SESSIONE ${followupMinutes()} MIN`, "CONFERME ATTIVE"];
  const engines = [];
  if (f.whisper) engines.push(`WHISPER CPU ${f.whisper}`);
  if (f.ollama) engines.push(`OLLAMA ${f.ollama}`);
  if (f.piper) engines.push(`PIPER ${f.piper}`);
  $("statusEngine").textContent = parts.join(" • ") + (engines.length ? "  |  " + engines.join(" • ") : "");
  const m = f.metrics || {};
  const mt = [];
  if (m.asr !== "—") mt.push(`ASR ${m.asr}s`);
  if (m.ollama !== "—") mt.push(`Ollama ${m.ollama}s`);
  if (m.tts !== "—") mt.push(`Piper ${m.tts}s`);
  if (m.turn !== "—") mt.push(`turno ${m.turn}s`);
  $("statusMetrics").textContent = mt.length ? "ULTIMI TEMPI • " + mt.join(" | ") : "ULTIMI TEMPI";
  if (f.whisper) $("infoWhisper").textContent = f.whisper;
  if (f.piper) $("infoPiper").textContent = f.piper;
}
function setOllamaStatus(online, installed) {
  const el = $("infoStatus");
  el.textContent = online === null || online === undefined ? "Da verificare"
    : !online ? "Non raggiungibile" : installed === false ? "Online · modello non trovato" : "Online";
  el.style.color = online ? (installed === false ? "var(--warn)" : "var(--success)") : "var(--text-muted)";
}
function followupMinutes() {
  const s = state.settings.followup_seconds;
  return s === 60 ? 1 : s === 600 ? 10 : 5;
}
function setDeviceLabel(text, warn = false) {
  const el = $("deviceLabel");
  el.textContent = text;
  el.style.color = warn ? "var(--warn)" : "";
}

/* ================= eventi backend ================= */
let analysisTimer = null;
function onScreenAnalysis(ev) {
  const badge = $("analysisBadge");
  if (!badge) return;
  clearTimeout(analysisTimer);
  if (!ev || ev.state === "idle") {
    badge.hidden = true;
    badge.className = "analysis-badge";
    return;
  }
  if (ev.state === "start") {
    badge.hidden = false;
    badge.className = "analysis-badge busy";
    badge.textContent = "Analisi schermo…";
    return;
  }
  const mode = ev.mode;
  if (mode === "ocr" || mode === "vision") {
    badge.hidden = false;
    badge.className = "analysis-badge " + mode;
    const target = ev.target ? " · " + ev.target : "";
    badge.textContent = (mode === "ocr" ? "OCR attivo" : "Vision attiva") + target;
    analysisTimer = setTimeout(() => {
      badge.hidden = true;
      badge.className = "analysis-badge";
    }, 2200);
  } else {
    badge.hidden = true;
    badge.className = "analysis-badge";
  }
}

function onEvent(ev) {
  if (state.discardTurn && (ev.type === "chat_delta" || ev.type === "stream_reset" ||
      (ev.type === "chat" && ev.role === "assistant"))) return;
  switch (ev.type) {
    case "log": appendLog(ev.text); break;
    case "log_clear": { const p = $("logPanel"); if (p) p.textContent = ""; logChars = 0; break; }
    case "screen_context":
      if (ev.busy) break;
      $("btnScreen").disabled = false;
      $("btnScreen").classList.remove("busy");
      if (ev.cancelled) break;
      state.screenInfo = ev.ok ? ev : null;
      if (ev.ok) {
        setScreenChip(true, ev.label || "Contesto schermo");
        showToast("Contesto schermo pronto: verrà allegato al prossimo messaggio", "");
      } else if (!ev.busy) {
        showToast("Lettura schermo non riuscita: " + (ev.error || "errore"), "err");
      }
      break;
    case "screen_clear": setScreenChip(false); state.screenInfo = null; break;
    case "open_screen_picker": openScreenPicker(); break;
    case "screen_preview": receiveScreenPreview(ev); break;
    case "screen_analysis": onScreenAnalysis(ev); break;
    case "hotkey_status":
      setHotkeyBadge(ev);
      break;
    case "screen_share": $("btnScreen").classList.toggle("captured", !!ev.active); break;
    case "turn": setTurn(ev); break;
    case "confirmation": showConfirmation(ev); break;
    case "chat": chatMessage(ev.role, ev.text); break;
    case "chat_delta": chatDelta(ev.text); break;
    case "chat_reset": chatReset(); break;
    case "stream_reset": resetStreamBubble(); break;
    case "tokens":
      if (typeof ev.prompt === "number") {
        state.realPromptTokens = ev.prompt;
        updateTokenEstimate();
      }
      break;
    case "status":
      setStatus(ev.title, ev.detail, ev.color || "muted", ev.key);
      if (ev.key === "processing" || ev.key === "executing") showTyping();
      if (["error", "stopped", "ready", "chat", "chat_done"].includes(ev.key)) removeTyping();
      break;
    case "footer": setFooter(ev); setSidebarMic(state.micEnabled, false); break;
    case "process":
      setRunning(!!ev.running);
      if (!ev.running) { state.awaitingTurn = false; clearTimeout(pendingTurnTimer); }
      break;
    case "mic_state":
      state.micEnabled = !!ev.enabled;
      $("micSwitch").checked = state.micEnabled;
      setSidebarMic(state.micEnabled, false);
      break;
    case "models": fillModels(ev.names || [], ev.selected || ""); break;
    case "models_status": setOllamaStatus(ev.online, ev.selected_installed); break;
    case "model_saved":
      if (ev.model) {
        selectModel(ev.model, true);
        if (state.settingsSnapshot) state.settingsSnapshot.ollama_model = ev.model;
        markSettingsDirty();
      }
      break;
    case "audio_devices": fillDevices(ev.labels || [], ev.keys || {}, ev.saved_key || "default", ev.error || ""); break;
    case "device_fallback": setDeviceLabel("Predefinito Windows · fallback", true); break;
    case "mic_test": onMicTest(ev); break;
    case "calibration": onCalibration(ev); break;
    case "notify": showToast(ev.text, ev.level === "error" ? "err" : ev.level === "warn" ? "warn" : ""); break;
  }
}
window.Phis = { onEvent };

function resetStreamBubble() {
  if (state.streamOpen && state.streamBubble) state.streamBubble.closest(".msg-row").remove();
  state.streamOpen = false; state.streamBubble = null; removeTyping();
}
function setTurn(ev) {
  const btn = $("btnSendChat");
  if (ev.state === "start") {
    state.turnId = ev.id; state.awaitingTurn = false; clearTimeout(pendingTurnTimer);
  }
  else if (ev.id === state.turnId) {
    if (ev.cancelled && state.streamOpen && state.streamBubble) {
      const text = state.streamBubble.textContent;
      finalizeStream(state.streamBubble, text);
      state.streamOpen = false; state.streamBubble = null;
    }
    state.turnId = null; removeTyping();
    if (state.discardTurn === ev.id) state.discardTurn = null;
    showConfirmation({ state: "closed" });
  }
  btn.textContent = state.turnId ? "Stop risposta" : "Invia";
  btn.type = state.turnId ? "button" : "submit";
}
function showConfirmation(ev) {
  if (ev.state === "closed" && ev.id && state.confirmation && ev.id !== state.confirmation.id) return;
  state.confirmation = ev.state === "open" ? ev : null;
  $("confirmationPanel").hidden = !state.confirmation;
  $("confirmationPanel").classList.toggle("critical", !!state.confirmation && ev.level === 3);
  if (state.confirmation) $("confirmationText").textContent =
    `${ev.level === 3 ? `Conferma critica ${ev.step}/2 · ` : "Conferma azione · "}${ev.preview}`;
}
function isConfirmationReply(text) {
  const value = text.toLowerCase().trim().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
  const allowed = state.confirmation && state.confirmation.level === 3
    ? [state.confirmation.step === 2 ? "confermo eliminazione" : "confermo azione critica", "no", "annulla", "stop"]
    : ["si", "confermo", "procedi", "ok", "si confermo", "no", "annulla", "stop", "non confermo"];
  return allowed.includes(value);
}
async function replyConfirmation(approved) {
  if (!state.confirmation) return;
  const id = state.confirmation.id;
  try {
    if (await state.api.confirm_action(id, approved)) {
      if (state.confirmation && state.confirmation.id === id) showConfirmation({ state: "closed" });
    }
    else showToast("Conferma scaduta o non inviata", "warn");
  } catch (_) { showToast("Conferma non inviata", "err"); }
}

/* ================= modello Ollama ================= */
const modelCanvas = document.createElement("canvas");
const modelCtx = modelCanvas.getContext("2d");
modelCtx.font = "600 12.5px system-ui, 'Segoe UI', sans-serif";

function fitModelPill() {
  const sel = $("homeModelSelect");
  const text = sel.options[sel.selectedIndex] ? sel.options[sel.selectedIndex].text : (sel.value || "");
  const w = Math.ceil(modelCtx.measureText(text).width) + 52;
  sel.style.width = Math.max(110, Math.min(320, w)) + "px";
}
function fillModels(names, selected) {
  state.models = names.slice();
  [$("homeModelSelect"), $("setModel")].forEach((sel) => {
    sel.innerHTML = "";
    names.forEach((n) => {
      const o = document.createElement("option");
      o.value = n; o.textContent = n;
      sel.appendChild(o);
    });
  });
  const model = names.includes(state.model) ? state.model
              : names.includes(selected) ? selected
              : names[0] || "";
  selectModel(model, true);
}
function selectModel(model, silent) {
  state.model = model || "";
  $("homeModelSelect").value = state.model;
  $("setModel").value = state.model;
  fitModelPill();
  $("infoModel").textContent = state.model || "—";
  if (!silent && state.api && state.model) state.api.set_ollama_model(state.model);
}

/* ================= dispositivi audio ================= */
function fillDevices(labels, keys, savedKey, error) {
  const previousKey = state.deviceKeys[selectedDeviceLabel()] || "default";
  const deviceEdited = state.settingsSnapshot && previousKey !== state.settingsSnapshot.audio_device;
  state.deviceLabels = labels.slice();
  state.deviceKeys = { ...keys };
  state.savedDeviceKey = savedKey;
  const sel = $("setDevice");
  sel.innerHTML = "";
  labels.forEach((label) => {
    const o = document.createElement("option");
    o.value = label; o.textContent = label;
    sel.appendChild(o);
  });
  let selected = "Predefinito Windows";
  for (const [label, key] of Object.entries(keys)) {
    if (key === savedKey) { selected = label; break; }
  }
  if (savedKey && savedKey !== "default" && selected === "Predefinito Windows") {
    const missing = `Non trovato · ${savedKey.slice(0, 60)}`;
    const o = document.createElement("option");
    o.value = missing; o.textContent = missing;
    sel.appendChild(o);
    state.deviceKeys[missing] = savedKey;
    selected = missing;
  }
  sel.value = selected;
  if (deviceEdited) {
    const entry = Object.entries(state.deviceKeys).find(([, key]) => key === previousKey);
    if (entry) sel.value = entry[0];
  } else if (state.settingsSnapshot) state.settingsSnapshot.audio_device = savedKey || "default";
  markSettingsDirty();
  if (error) setAudioStatus(error, "warn");
  syncDeviceLabel();
}
function syncDeviceLabel() {
  const key = state.savedDeviceKey || "default";
  for (const [label, k] of Object.entries(state.deviceKeys)) {
    if (k === key) { setDeviceLabel(label); return; }
  }
  setDeviceLabel(key === "default" ? "Predefinito Windows" : "Microfono salvato non trovato");
}
function selectedDeviceLabel() { return $("setDevice").value || "Predefinito Windows"; }
function setAudioStatus(text, kind = "") {
  const el = $("audioStatus");
  el.textContent = text;
  el.className = "audio-status" + (kind ? " " + kind : "");
}

/* ================= test microfono ================= */
function onMicTest(ev) {
  state.micTestBusy = !!ev.busy;
  setRunning(state.running);
  if (ev.ok === null) { setAudioStatus("Parla normalmente per due secondi…"); return; }
  if (!ev.ok) { setAudioStatus("Test non riuscito: " + (ev.error || "errore"), "err"); return; }
  setAudioStatus(`RMS ${ev.rms}% · picco ${ev.peak}% · clipping ${ev.clipped}% — ${ev.hint}`, ev.level === "warn" ? "warn" : "ok");
}

/* ================= calibrazione ================= */
function onCalibration(ev) {
  const noiseBtn = $("btnCalNoise");
  const speechBtn = $("btnCalSpeech");
  const saveBtn = $("btnCalSave");
  const result = $("calResult");
  state.calBusy = false;
  setRunning(state.running);
  switch (ev.stage) {
    case "noise_done":
      speechBtn.disabled = false;
      noiseBtn.disabled = true;
      noiseBtn.textContent = "✓ Rumore registrato";
      result.textContent = "Rumore acquisito. Ora premi «Registra frase» e parla con voce normale.";
      break;
    case "result": {
      const r = ev.result || {};
      const warn = r.warning ? `\n\n${r.warning}` : "\n\nLa separazione dei livelli è sufficiente.";
      result.textContent =
        `Valori proposti\n` +
        `  Guadagno: ${Number(r.gain).toFixed(2)}×\n` +
        `  Soglia VAD: ${Number(r.vad_threshold).toFixed(2)}\n\n` +
        `Picco voce: ${Math.round((r.speech_peak || 0) * 100)}%` +
        `  ·  clipping in ingresso: ${((r.hardware_clipping_fraction || 0) * 100).toFixed(2)}%\n` +
        `Separazione voce/rumore: ${Number(r.speech_probability_p20 || 0).toFixed(2)} / ${Number(r.noise_probability_p95 || 0).toFixed(2)}` +
        warn + `\n\nControlla i valori e conferma per salvarli.`;
      speechBtn.disabled = true;
      saveBtn.disabled = false;
      break;
    }
    case "saved":
      $("calPanel").hidden = true;
      resetCalButtons();
      setAudioStatus(`Calibrazione salvata · guadagno ${Number(ev.gain).toFixed(2)}× · soglia VAD ${Number(ev.vad_threshold).toFixed(2)}.`, "ok");
      $("gainSlider").value = ev.gain;
      $("vadSlider").value = ev.vad_threshold;
      if (state.settingsSnapshot) {
        state.settingsSnapshot.input_gain = Number(ev.gain);
        state.settingsSnapshot.vad_threshold = Number(ev.vad_threshold);
      }
      markSettingsDirty();
      updateSliderLabels();
      state.api.list_audio_devices();
      break;
    case "error":
      result.textContent = `Calibrazione interrotta: ${ev.error}\n\nAggiorna l'elenco o seleziona un microfono collegato, poi riparti.`;
      resetCalButtons();
      break;
  }
}
function resetCalButtons() {
  const noiseBtn = $("btnCalNoise");
  const speechBtn = $("btnCalSpeech");
  const saveBtn = $("btnCalSave");
  noiseBtn.disabled = false;
  noiseBtn.textContent = "1  Registra rumore · 3 s";
  speechBtn.disabled = true;
  speechBtn.textContent = "2  Registra frase · 4 s";
  saveBtn.disabled = true;
}

/* ================= impostazioni ================= */
function fillSelect(el, values, current) {
  el.innerHTML = "";
  values.forEach((v) => {
    const o = document.createElement("option");
    o.value = v; o.textContent = v;
    el.appendChild(o);
  });
  if (current !== undefined) el.value = current;
}
function updateSliderLabels() {
  $("gainVal").textContent = Number($("gainSlider").value).toFixed(2) + "×";
  $("vadVal").textContent = Number($("vadSlider").value).toFixed(2);
}
function populateSettings(s) {
  state.settings = { ...s };
  fillSelect($("setMode"), ["Più rapida", "Più precisa"],
             s.response_mode === "quality" ? "Più precisa" : "Più rapida");
  fillSelect($("setWhisper"), ["Base · più veloce", "Small · più precisa"],
             s.whisper_model === "small" ? "Small · più precisa" : "Base · più veloce");
  fillSelect($("setFollowup"), ["1 minuto", "5 minuti", "10 minuti"],
             { 60: "1 minuto", 300: "5 minuti", 600: "10 minuti" }[s.followup_seconds] || "5 minuti");
  fillSelect($("setKeepalive"), ["Scarica subito", "Mantieni 5 minuti", "Mantieni 15 minuti"],
             { "0": "Scarica subito", "5m": "Mantieni 5 minuti", "15m": "Mantieni 15 minuti" }[s.ollama_keep_alive] || "Mantieni 5 minuti");
  const silenceOptions = ["0.35", "0.40", "0.50", "0.55", "0.65", "0.75", "0.90", "1.00"];
  const silenceCurrent = Number(s.vad_silence_seconds).toFixed(2);
  if (!silenceOptions.includes(silenceCurrent)) silenceOptions.push(silenceCurrent);
  fillSelect($("setSilence"), silenceOptions, silenceCurrent);
  $("gainSlider").value = s.input_gain;
  $("vadSlider").value = s.vad_threshold;
  updateSliderLabels();
  $("setMotion").checked = !!s.reduce_motion;
  document.body.classList.toggle("reduce-motion", !!s.reduce_motion);
  $("setTray").checked = s.close_to_tray !== false;
  const hk = s.mini_hotkey || "ctrl+shift+space";
  const hkSel = $("setHotkey");
  if (![...hkSel.options].some((o) => o.value === hk)) {
    const opt = document.createElement("option");
    opt.value = hk; opt.textContent = hk;
    hkSel.appendChild(opt);
  }
  hkSel.value = hk;
  $("setScreenMode").value = ["auto", "ocr", "vision"].includes(s.screen_mode) ? s.screen_mode : "auto";
  const acc = $("accountInfo");
  if (state.owner) {
    acc.textContent = state.ownerOk
      ? `Account Windows: ${state.owner} · autorizzato per ${state.ownerName}`
      : `Account Windows: ${state.owner} · non autorizzato; richiesto ${state.ownerName}`;
    acc.className = "account-info " + (state.ownerOk ? "ok" : "bad");
  }
  $("infoSavedModel").textContent = s.ollama_model || "predefinito";
  updateTokenEstimate();
  state.settingsSnapshot = collectSettings();
  markSettingsDirty();
}
function collectSettings() {
  return {
    response_mode: $("setMode").value,
    followup_seconds: $("setFollowup").value,
    ollama_keep_alive: $("setKeepalive").value,
    whisper_model: $("setWhisper").value,
    ollama_model: state.model || "",
    audio_device: state.deviceKeys[selectedDeviceLabel()] || "default",
    input_gain: Number($("gainSlider").value),
    vad_threshold: Number($("vadSlider").value),
    vad_silence_seconds: Number($("setSilence").value),
    reduce_motion: $("setMotion").checked,
    close_to_tray: $("setTray").checked,
    screen_mode: $("setScreenMode").value,
  };
}
function markSettingsDirty() {
  if (!state.settingsSnapshot) return;
  $("settingsDirty").hidden = JSON.stringify(collectSettings()) === JSON.stringify(state.settingsSnapshot);
}
async function saveSettings() {
  let res;
  try { res = await state.api.save_settings(collectSettings()); }
  catch (error) { res = { ok: false, error: String(error) }; }
  if (res && res.ok) {
    state.settings = res.settings || state.settings;
    state.savedDeviceKey = state.settings.audio_device;
    syncDeviceLabel();
    populateSettings(state.settings);
    showToast("Impostazioni salvate", "");
  } else {
    showToast("Impostazioni non salvate: " + ((res && res.error) || "errore"), "err");
  }
}

/* ================= contesto schermo ================= */
function setScreenChip(visible, label) {
  state.screenAttached = !!visible;
  const chip = $("screenChip");
  chip.hidden = !visible;
  if (visible) $("screenChipLabel").textContent = label || "Contesto schermo";
}
function openScreenModal() {
  const info = state.screenInfo;
  if (!info) return;
  const src = { selection: "selezione", ocr: "OCR", vision: "Vision" }[info.source] || info.source || "—";
  $("screenModalMeta").textContent =
    `Finestra: ${info.window_title || "—"}  ·  Processo: ${info.process || "—"}  ·  ` +
    `Sorgente: ${src}  ·  ${String(info.text || "").length.toLocaleString("it-IT")} caratteri` +
    (info.self_window ? "  ·  ATTENZIONE: possibile finestra Phis" : "");
  $("screenModalText").textContent = info.model_text || info.text || "(nessun testo)";
  setThumbnail($("attachedThumbnail"), info.thumbnail);
  $("screenModal").showModal();
  $("screenModalClose").focus();
}
function setThumbnail(img, thumbnail) {
  const valid = typeof thumbnail === "string" && thumbnail.startsWith("data:image/jpeg;base64,");
  img.hidden = !valid;
  if (valid) img.src = thumbnail;
  else img.removeAttribute("src");
}
function resetPickerPreview() {
  state.screenPreviewToken = null;
  $("pickerAttach").disabled = true;
  $("pickerTextLabel").hidden = true;
  setThumbnail($("pickerThumbnail"), null);
}
let pickerReset = Promise.resolve();
function invalidatePickerPreview() {
  resetPickerPreview();
  pickerReset = pickerReset.then(() => state.api.cancel_screen_preview()).catch(() => {});
}
async function loadPickerTargets() {
  const select = $("pickerTarget");
  select.replaceChildren();
  $("pickerCapture").disabled = true;
  $("pickerStatus").textContent = "Caricamento delle finestre…";
  try {
    const targets = await state.api.list_screen_targets();
    if (!$("screenPicker").open) return;
    targets.forEach(target => {
      const option = document.createElement("option");
      option.value = target.id;
      option.textContent = target.title + (target.process ? " · " + target.process : "");
      select.appendChild(option);
      if (target.recommended) select.value = target.id;
    });
    $("pickerCapture").disabled = !targets.length;
    $("pickerStatus").textContent = targets.length
      ? "Seleziona la finestra e il metodo. Scrivi prima la domanda in chat per guidare Vision. Nulla viene allegato fino alla conferma."
      : "Nessuna finestra esterna disponibile. Aprine una e aggiorna l'elenco.";
  } catch (_) { $("pickerStatus").textContent = "Impossibile elencare le finestre."; }
}
function openScreenPicker() {
  const dialog = $("screenPicker");
  if (dialog.open) { dialog.focus(); return; }
  state.pickerAttached = false;
  resetPickerPreview();
  $("pickerTarget").disabled = $("pickerMode").disabled = $("pickerRefresh").disabled = false;
  $("pickerMode").value = state.settings.screen_mode || "auto";
  dialog.showModal();
  loadPickerTargets();
}
function receiveScreenPreview(ev) {
  if (!$("screenPicker").open) return;
  $("pickerTarget").disabled = $("pickerMode").disabled = $("pickerRefresh").disabled = false;
  $("pickerCapture").disabled = !$("pickerTarget").value;
  resetPickerPreview();
  if (!ev.ok) {
    $("pickerStatus").textContent = ev.error || "Cattura non riuscita.";
    return;
  }
  state.screenPreviewToken = ev.id;
  const source = { vision: "Vision", ocr: "OCR", selection: "Testo selezionato" }[ev.source] || ev.source;
  $("pickerStatus").textContent = (ev.window_title || "Finestra") + " · " + source +
    (ev.warning ? " · " + ev.warning : "") +
    (!ev.thumbnail ? " · Anteprima immagine non disponibile." : "");
  setThumbnail($("pickerThumbnail"), ev.thumbnail);
  $("pickerText").value = ev.model_text || ev.text || "";
  $("pickerTextLabel").hidden = false;
  $("pickerAttach").disabled = false;
}
function closeScreenModal() { $("screenModal").close(); }
function bindScreenChip() {
  $("btnScreen").addEventListener("click", () => {
    openScreenPicker();
  });
  const picker = $("screenPicker");
  $("pickerClose").addEventListener("click", () => picker.close());
  $("pickerCancel").addEventListener("click", () => picker.close());
  picker.addEventListener("close", () => {
    if (!state.pickerAttached) invalidatePickerPreview();
    resetPickerPreview();
    $("btnScreen").focus();
  });
  $("pickerRefresh").addEventListener("click", () => {
    invalidatePickerPreview(); loadPickerTargets();
  });
  ["pickerTarget", "pickerMode"].forEach(id => $(id).addEventListener("change", () => {
    invalidatePickerPreview();
    $("pickerStatus").textContent = "Cattura una nuova anteprima per questa scelta.";
  }));
  $("pickerCapture").addEventListener("click", async () => {
    const target = $("pickerTarget").value;
    if (!target) return;
    resetPickerPreview();
    $("pickerTarget").disabled = $("pickerMode").disabled = $("pickerRefresh").disabled = true;
    $("pickerCapture").disabled = true;
    $("pickerStatus").textContent = "Analisi locale in corso… Vision può richiedere tempo.";
    try {
      await pickerReset;
      if (!$("screenPicker").open) return;
      await state.api.capture_screen($("chatInput").value || "", target, $("pickerMode").value, true);
    }
    catch (_) { receiveScreenPreview({ ok: false, error: "Cattura non riuscita." }); }
  });
  $("pickerAttach").addEventListener("click", async () => {
    if (!state.screenPreviewToken) return;
    try {
      if (await state.api.attach_screen_preview(state.screenPreviewToken)) {
        state.pickerAttached = true; picker.close();
      } else showToast("Anteprima scaduta. Cattura di nuovo.", "warn");
    } catch (_) { showToast("Allegato non riuscito", "err"); }
  });
  $("screenChip").addEventListener("click", (e) => {
    if (e.target.closest("#screenChipClose")) return;
    openScreenModal();
  });
  $("screenChip").addEventListener("keydown", e => {
    if (e.target === $("screenChip") && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); openScreenModal(); }
  });
  $("screenChipClose").addEventListener("click", (e) => {
    e.stopPropagation();
    setScreenChip(false);
    state.screenInfo = null;
    state.api.clear_screen_context();
  });
  $("screenModalClose").addEventListener("click", closeScreenModal);
  $("screenModal").addEventListener("click", (e) => {
    if (e.target === $("screenModal")) closeScreenModal();
  });
  $("screenModal").addEventListener("close", () => {
    if (!$("screenChip").hidden) $("screenChip").focus();
    else $("btnScreen").focus();
  });
}

/* ================= hotkey Mini-Phis ================= */
function setHotkeyBadge(ev) {
  const badge = $("hotkeyBadge");
  if (!badge || !ev) return;
  badge.textContent = ev.ok ? "Attiva" : "Occupata";
  badge.className = "hotkey-badge " + (ev.ok ? "ok" : "bad");
  badge.title = ev.ok ? `Combinazione registrata: ${ev.combo || ""}` : (ev.error || "Combinazione non disponibile");
}
function bindHotkeySetting() {
  $("setHotkey").addEventListener("change", async (e) => {
    const res = await state.api.update_mini_hotkey(e.target.value);
    if (res && res.ok) {
      showToast("Scorciatoia aggiornata: " + (res.hotkey || e.target.value), "");
    } else {
      showToast("Scorciatoia non registrata: " + ((res && res.error) || "errore"), "err");
    }
  });
}

/* ================= memoria utente ================= */
const MEM_CATEGORY_LABELS = {
  preferenza: "preferenza", abitudine: "abitudine", app: "app",
  persona: "persona", correzione: "correzione", vocabolario: "vocabolario",
};
async function loadMemory() {
  void loadTuning();
  const list = $("memList");
  if (!list || !state.api) return;
  list.innerHTML = '<div class="mem-empty">Carico…</div>';
  let res;
  try { res = await state.api.get_memory(); } catch (error) { res = { ok: false, error: String(error) }; }
  if (!res || !res.ok) {
    list.textContent = "Memoria non leggibile" + (res && res.error ? ": " + res.error : "");
    return;
  }
  $("memFrozen").checked = !!res.frozen;
  const facts = res.facts || [];
  $("memCount").textContent = `(${facts.length})` +
    (res.pending ? ` · ${res.pending} in attesa` : "");
  $("memStatus").textContent = res.frozen
    ? "Apprendimento congelato: nessuna nuova scrittura nel profilo."
    : "I dati stanno in data/ dentro la cartella Phis: nessun upload, nessuna rete." +
      (res.pending ? ` ${res.pending} fatti in attesa di conferma.` : "");
  if (!facts.length) {
    list.innerHTML = '<div class="mem-empty">Nessun fatto registrato. ' +
      'Dì «ricorda che …» oppure lascia che Phis impari dai tuoi comandi.</div>';
    return;
  }
  list.innerHTML = "";
  facts.forEach((f) => {
    const item = document.createElement("div");
    item.className = "mem-item";
    const head = document.createElement("div");
    head.className = "mem-item-head";
    const badge = document.createElement("span");
    badge.className = "mem-badge " + (f.stato === "confermato" ? "ok" : "warn");
    badge.textContent = f.stato === "confermato" ? "confermato" : "provvisorio";
    const cat = document.createElement("span");
    cat.className = "mem-cat";
    cat.textContent = MEM_CATEGORY_LABELS[f.categoria] || f.categoria || "—";
    head.appendChild(badge);
    head.appendChild(cat);
    const text = document.createElement("div");
    text.className = "mem-text";
    text.textContent = f.testo || "";
    const meta = document.createElement("div");
    meta.className = "mem-meta";
    meta.textContent = `${f.data || ""} · fonte: ${f.fonte || "—"}` +
      (typeof f.confidenza === "number" ? ` · confidenza ${Math.round(f.confidenza * 100)}%` : "");
    const del = document.createElement("button");
    del.className = "btn-secondary btn-small mem-del";
    del.type = "button";
    del.textContent = "Elimina";
    del.addEventListener("click", () => {
      del.hidden = true;
      const confirm = document.createElement("div"); confirm.className = "mem-confirm";
      const label = document.createElement("span"); label.textContent = "Rimuovere questo fatto?";
      const yes = document.createElement("button"); yes.type = "button"; yes.textContent = "Rimuovi";
      const no = document.createElement("button"); no.type = "button"; no.textContent = "Annulla";
      no.addEventListener("click", () => { confirm.remove(); del.hidden = false; del.focus(); });
      yes.addEventListener("click", async () => {
        yes.disabled = no.disabled = true;
        let out;
        try { out = await state.api.memory_delete(f.id); } catch (_) { out = null; }
        if (out && out.ok) { showToast("Fatto rimosso (resta nello storico modifiche)"); loadMemory(); }
        else { yes.disabled = no.disabled = false; showToast("Eliminazione non riuscita", "err"); }
      });
      confirm.append(label, yes, no); item.appendChild(confirm); no.focus();
    });
    item.appendChild(head);
    item.appendChild(text);
    item.appendChild(meta);
    item.appendChild(del);
    list.appendChild(item);
  });
}

/* ================= tuning controllato ================= */
function tuningValueText(p) {
  if (Array.isArray(p.choices)) return p.choices.join(" / ");
  const parts = [];
  if (p.min !== null && p.min !== undefined) parts.push(`min ${p.min}`);
  if (p.max !== null && p.max !== undefined) parts.push(`max ${p.max}`);
  if (p.step) parts.push(`step ${p.step}`);
  return parts.join(" · ");
}
async function loadTuning() {
  const paramsEl = $("tuneParams");
  const histEl = $("tuneHistory");
  if (!paramsEl || !state.api) return;
  let res;
  try { res = await state.api.get_tuning(); } catch (error) { res = { ok: false, error: String(error) }; }
  if (!res || !res.ok) {
    $("tuneStatus").textContent = "Tuning non disponibile" +
      (res && res.error ? ": " + res.error : "");
    return;
  }
  $("tuneFrozen").checked = !!res.frozen;
  const exp = res.experiment;
  const progress = $("tuneProgress");
  progress.hidden = !exp;
  if (exp) { progress.max = res.min_interactions || 30; progress.value = exp.collected || 0; }
  $("tuneStatus").textContent = exp
    ? `Esperimento: ${exp.param} ${exp.old_value} → ${exp.new_value} · ${exp.collected}/${res.min_interactions || 30} interazioni`
    : (res.last_decision
       ? `Ultima decisione: ${res.last_decision.param} → ${res.last_decision.value} accettata`
       : "In attesa di dati sufficienti per il primo esperimento.");
  paramsEl.innerHTML = "";
  Object.entries(res.params || {}).forEach(([name, p]) => {
    const row = document.createElement("div");
    row.className = "tune-param";
    const label = document.createElement("span");
    label.className = "tune-param-name";
    label.textContent = name;
    label.title = p.description || "";
    const value = document.createElement("span");
    value.className = "tune-param-value";
    value.textContent = String(p.value);
    const limits = document.createElement("span");
    limits.className = "tune-param-limits";
    limits.textContent = tuningValueText(p);
    row.appendChild(label);
    row.appendChild(value);
    row.appendChild(limits);
    paramsEl.appendChild(row);
  });
  histEl.innerHTML = "";
  (res.history || []).slice(-8).reverse().forEach((h) => {
    const line = document.createElement("div");
    line.className = "tune-hist-line" + (h.event === "decision" ? (h.decision === "accept" ? " accepted" : " rollback") : "");
    const when = (h.ts || "").slice(5, 16).replace("T", " ");
    let text;
    if (h.event === "experiment_start") {
      text = `${when} · prova ${h.param}: ${h.old} → ${h.new}`;
    } else if (h.event === "decision") {
      const m = h.metrics || {};
      text = `${when} · ${h.decision === "accept" ? "✓ accettato" : "↩ rollback"} ${h.param} ` +
        `(latenza ${m.latency_before}→${m.latency_after}, errori ${m.errors_before}→${m.errors_after})`;
    } else if (h.event === "manual_undo") {
      text = `${when} · annullata manualmente ${h.param} → ${h.restored}`;
    } else if (h.event === "freeze" || h.event === "unfreeze") {
      text = `${when} · tuning ${h.event === "freeze" ? "congelato" : "riattivato"}`;
    } else {
      text = `${when} · ${h.event}`;
    }
    line.textContent = text;
    histEl.appendChild(line);
  });
}

/* ================= chat send ================= */
async function sendChat() {
  const input = $("chatInput");
  const text = input.value.trim();
  const reply = !!state.confirmation && isConfirmationReply(text);
  if (!text || state.sending || state.awaitingTurn || (state.turnId && !reply)) return;
  state.sending = true;
  if (!state.turnId) state.awaitingTurn = true;
  const attach = !reply && state.screenAttached;
  try {
    const ok = await state.api.send_chat(text, attach);
    if (ok) {
      if (input.value.trim() === text) { input.value = ""; resizeChatInput(); }
      if (state.awaitingTurn) {
        clearTimeout(pendingTurnTimer);
        pendingTurnTimer = setTimeout(() => { state.awaitingTurn = false; }, 30000);
      }
    } else { state.awaitingTurn = false; showToast("Messaggio non inviato. Puoi riprovare.", "err"); }
  } catch (_) { state.awaitingTurn = false; showToast("Messaggio non inviato. Puoi riprovare.", "err"); }
  finally { state.sending = false; }
}
function resizeChatInput() {
  const input = $("chatInput"); input.style.height = "auto";
  input.style.height = Math.min(input.scrollHeight, 140) + "px";
}

/* ================= init ================= */
async function init() {
  initNav();
  initHomeTabs();
  bindUi();
  bindScreenChip();
  bindHotkeySetting();

  $("chatMessages").addEventListener("scroll", () => {
    state.chatNearBottom = isNearBottom();
    $("btnChatBottom").hidden = state.chatNearBottom || state.homeTab === "log";
  });
  $("btnChatBottom").addEventListener("click", () => { scrollToBottom(true); $("btnChatBottom").hidden = true; });
  $("chatInput").addEventListener("input", resizeChatInput);
  $("chatInput").addEventListener("keydown", e => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      if (!state.turnId || state.confirmation) sendChat();
    }
  });
  $("logPanel").addEventListener("scroll", () => {
    const el = $("logPanel");
    state.logNearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 48;
  });
  $("homeModelSelect").addEventListener("change", () => selectModel($("homeModelSelect").value, false));
  $("setModel").addEventListener("change", () => selectModel($("setModel").value, false));
  window.addEventListener("resize", fitModelPill);

  const st = await state.api.get_state();
  state.settings = st.settings || {};
  state.running = !!st.running;
  state.ready = !!st.ready;
  state.micEnabled = st.mic_enabled !== false;
  state.chatSession = !!st.chat_session;
  state.owner = st.owner || "";
  state.ownerName = st.owner_name || "";
  state.ownerOk = !!st.owner_ok;
  setOllamaStatus(st.ollama_online);
  if (st.engines) {
    $("infoWhisper").textContent = st.engines.whisper;
    $("infoPiper").textContent = st.engines.piper;
  }
  state.contextLimit = st.context || 4096;
  state.promptOverhead = st.prompt_overhead || 0;
  state.model = String((st.settings || {}).ollama_model || "").trim();
  if (st.hotkey_status) setHotkeyBadge(st.hotkey_status);
  if (st.turn_id) setTurn({ state: "start", id: st.turn_id });
  if (st.confirmation) showConfirmation(st.confirmation);
  if (st.screen_context) {
    state.screenInfo = st.screen_context; setScreenChip(true, st.screen_context.label);
  }
  const savedModel = state.model;
  $("micSwitch").checked = state.micEnabled;
  setRunning(state.running);
  setSidebarMic(state.micEnabled, false);
  populateSettings(state.settings);
  if (st.models && st.models.length) fillModels(st.models, savedModel);
  else if (state.model) selectModel(state.model, true);
  $("infoRoot").textContent = st.root || "";
  $("infoUser").textContent = st.owner || "non rilevato";
  renderEmptyChat();
  scrollToBottom(true);
  updateTokenEstimate();
  state.api.refresh_ollama_models();
  state.api.list_audio_devices();
}

function bindUi() {
  $("micBtn").addEventListener("click", () => {
    if (state.running) state.api.stop();
    else state.api.start();
  });
  $("chatForm").addEventListener("submit", (e) => { e.preventDefault(); sendChat(); });
  $("btnSendChat").addEventListener("click", async (e) => {
    if (!state.turnId) return;
    e.preventDefault();
    try { if (!await state.api.cancel_turn(state.turnId)) showToast("Turno già terminato", "warn"); }
    catch (_) { showToast("Arresto non riuscito", "err"); }
  });
  $("confirmAction").addEventListener("click", () => replyConfirmation(true));
  $("cancelAction").addEventListener("click", () => replyConfirmation(false));
  $("micSwitch").addEventListener("change", (e) => {
    state.micEnabled = e.target.checked;
    state.api.set_mic_enabled(state.micEnabled);
    setSidebarMic(state.micEnabled, false);
  });
  $("btnMini").addEventListener("click", () => state.api.toggle_mini());
  $("btnLog").addEventListener("click", () => state.api.open_log());
  $("btnGuide").addEventListener("click", () => state.api.open_guide());
  $("btnFolder").addEventListener("click", () => state.api.open_folder());

  $("btnRefreshDevices").addEventListener("click", () => state.api.list_audio_devices());
  $("btnMicTest").addEventListener("click", () => {
    if (state.running) { showToast("Ferma Phis prima di provare il microfono.", "warn"); return; }
    state.micTestBusy = true;
    setRunning(state.running);
    state.api.test_microphone(selectedDeviceLabel(), Number($("gainSlider").value));
  });
  $("btnCalibrate").addEventListener("click", () => {
    const panel = $("calPanel");
    panel.hidden = !panel.hidden;
    if (!panel.hidden) {
      $("calResult").textContent = "La calibrazione non modifica le impostazioni finché non confermi.";
      resetCalButtons();
    }
  });
  $("btnCalNoise").addEventListener("click", () => {
    state.calBusy = true; setRunning(state.running);
    $("calResult").textContent = "Resta in silenzio mentre registro il rumore ambientale…";
    state.api.calibrate_capture("noise", selectedDeviceLabel());
  });
  $("btnCalSpeech").addEventListener("click", () => {
    state.calBusy = true; setRunning(state.running);
    $("calResult").textContent = "Pronuncia una frase continua a volume normale…";
    state.api.calibrate_capture("speech", selectedDeviceLabel());
  });
  $("btnCalSave").addEventListener("click", () => state.api.calibrate_confirm());
  $("btnCalReset").addEventListener("click", () => {
    $("calPanel").hidden = true;
    state.api.calibrate_reset();
  });
  $("btnSave").addEventListener("click", saveSettings);
  $("btnRetryModels").addEventListener("click", () => state.api.refresh_ollama_models());
  $("page-settings").addEventListener("input", markSettingsDirty);
  $("page-settings").addEventListener("change", () => {
    document.body.classList.toggle("reduce-motion", $("setMotion").checked);
    markSettingsDirty();
  });
  $("setMotion").addEventListener("change", () => {
    if (state.api) state.api.preview_motion($("setMotion").checked);
  });
  $("btnNewChat").addEventListener("click", () => {
    state.discardTurn = state.turnId; state.api.new_chat();
  });
  $("btnCtxWarnClose").addEventListener("click", () => {
    state.ctxDismissed = true;
    $("ctxWarn").hidden = true;
  });
  $("gainSlider").addEventListener("input", updateSliderLabels);
  $("vadSlider").addEventListener("input", updateSliderLabels);
  $("memFrozen").addEventListener("change", async (e) => {
    const res = await state.api.memory_set_frozen(e.target.checked);
    if (res && res.ok) {
      showToast(res.frozen ? "Apprendimento congelato" : "Apprendimento riattivato", "");
      loadMemory();
    } else {
      e.target.checked = !e.target.checked;
      showToast("Impostazione memoria non salvata", "err");
    }
  });
  $("tuneFrozen").addEventListener("change", async (e) => {
    const res = await state.api.tuning_set_frozen(e.target.checked);
    if (res && res.ok) {
      showToast(res.frozen ? "Tuning congelato" : "Tuning riattivato", "");
      loadTuning();
    } else {
      e.target.checked = !e.target.checked;
      showToast("Impostazione tuning non salvata", "err");
    }
  });
  $("btnTuneUndo").addEventListener("click", async () => {
    const res = await state.api.tuning_undo();
    if (res && res.ok) {
      showToast(res.text || "Fatto", "");
      loadTuning();
    } else {
      showToast("Rollback non riuscito: " + ((res && res.error) || "errore"), "err");
    }
  });
}

window.addEventListener("pywebviewready", () => {
  state.api = window.pywebview.api;
  init();
});
window.addEventListener("DOMContentLoaded", () => {
  setTimeout(() => {
    if (!state.api && window.pywebview && window.pywebview.api) {
      state.api = window.pywebview.api;
      init();
    }
  }, 300);
});
