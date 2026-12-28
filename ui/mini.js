(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var state = { running: false, micEnabled: true, turnId: null, confirmation: null,
    screen: null, mode: "", stream: "", lastAnswer: "", lastRequest: "", analysis: false, awaiting: false };
  var expandedHeight = 260, lastHeight = 56, resizeTimer, pendingTimer, dragging = false;
  var card = $("card"), body = $("cardBody"), input = $("miniInput"), dot = document.querySelector(".dot");
  function api() { return window.pywebview && window.pywebview.api; }
  function contextVisible() { return !!state.screen || state.analysis; }
  function updateContext() {
    $("contextLine").hidden = !contextVisible();
    $("screenPreview").hidden = $("btnRemoveScreen").hidden = !state.screen;
    $("btnScreen").classList.toggle("captured", !!state.screen);
    $("btnScreen").setAttribute("aria-pressed", String(!!state.screen));
    fit();
  }
  function desiredHeight() {
    var base = 56 + (contextVisible() ? 30 : 0);
    return Math.min(900, base + (state.mode ? Math.max(104, expandedHeight - 56) : 0));
  }
  function fit() {
    if (dragging) return;
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(function () {
      var height = desiredHeight();
      if (height === lastHeight || !api()) return;
      lastHeight = height;
      try { api().mini_resize(null, height); } catch (_) {}
    }, 30);
  }
  function display(mode, title, text) {
    state.mode = mode;
    card.hidden = !mode;
    $("resizeFooter").hidden = !mode;
    card.className = "card" + (mode === "confirm" ? (state.confirmation && state.confirmation.level === 3 ? " critical" : " confirm") : "");
    $("cardTitle").textContent = title || "";
    $("cardLevel").hidden = mode !== "confirm";
    $("cardMeta").hidden = true;
    $("miniConfirm").hidden = $("miniReject").hidden = mode !== "confirm";
    $("btnCopy").hidden = !["answer", "screen"].includes(mode);
    body.textContent = text || "";
    body.scrollTop = body.scrollHeight;
    fit();
  }
  function hideCard() {
    if (state.confirmation) return;
    display("", "", "");
  }
  function screenPreview() {
    if (!state.screen || state.confirmation) return;
    var info = state.screen;
    display("screen", "Schermo allegato", info.text || "(nessun testo)");
    $("cardMeta").hidden = false;
    $("cardMeta").textContent = [info.window_title || info.label, info.process, info.source].filter(Boolean).join(" · ");
    body.scrollTop = 0;
  }
  function confirm(ev) {
    if (ev.state === "closed") {
      if (!state.confirmation || (ev.id && ev.id !== state.confirmation.id)) return;
      state.confirmation = null;
      display("notice", "Conferma chiusa", "La richiesta di conferma è terminata.");
      return;
    }
    if (ev.state !== "open") return;
    state.confirmation = ev;
    display("confirm", "Conferma richiesta", ev.preview);
    $("cardLevel").textContent = ev.level === 3 ? "Critica " + ev.step + "/2" : "Livello 2";
    $("miniConfirm").disabled = $("miniReject").disabled = false;
    $("miniReject").focus();
  }
  [true, false].forEach(function (approved) {
    $(approved ? "miniConfirm" : "miniReject").addEventListener("click", async function () {
      if (!state.confirmation) return;
      var id = state.confirmation.id;
      $("miniConfirm").disabled = $("miniReject").disabled = true;
      try {
        if (await api().confirm_action(id, approved)) return;
      } catch (_) {}
      $("miniConfirm").disabled = $("miniReject").disabled = false;
    });
  });
  function setTurn(ev) {
    if (ev.state === "start") state.turnId = ev.id;
    else if (state.turnId === ev.id) {
      state.turnId = null;
      if (ev.cancelled && state.mode === "answer" && state.stream) {
        state.lastAnswer = state.stream;
        display("notice", "Risposta interrotta", state.stream);
      }
    }
    var stop = !!state.turnId;
    $("btnSend").classList.toggle("stopping", stop);
    $("btnSend").title = stop ? "Ferma risposta" : "Invia";
    $("btnSend").setAttribute("aria-label", $("btnSend").title);
    input.placeholder = stop ? "Elaborazione…" : state.micEnabled && state.running ? "In ascolto…" : "Chiedi a Phis…";
  }
  function syncRunning(running, enabled) {
    state.running = !!running;
    if (typeof enabled === "boolean") state.micEnabled = enabled;
    var listening = state.running && state.micEnabled;
    $("btnMic").classList.toggle("listening", listening);
    $("btnMic").setAttribute("aria-pressed", String(listening));
    $("btnMic").title = listening ? "Ferma ascolto" : "Avvia ascolto";
    $("btnMic").setAttribute("aria-label", $("btnMic").title);
    input.placeholder = state.turnId ? "Elaborazione…" : listening ? "In ascolto…" : "Chiedi a Phis…";
  }
  function confirmationReply(text) {
    if (!state.confirmation) return false;
    var value = text.toLowerCase().trim().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
    var allowed = state.confirmation.level === 3
      ? [state.confirmation.step === 2 ? "confermo eliminazione" : "confermo azione critica", "no", "annulla", "stop"]
      : ["si", "confermo", "procedi", "ok", "si confermo", "no", "annulla", "stop", "non confermo"];
    return allowed.includes(value);
  }
  async function sendText() {
    var text = input.value.trim();
    var reply = confirmationReply(text);
    if (!text || state.sending || state.awaiting || (state.turnId && !reply)) return;
    state.sending = true;
    if (!state.turnId) state.awaiting = true;
    try {
      if (await api().send_chat(text, !reply && !!state.screen)) {
        if (!reply) state.lastRequest = text;
        if (input.value.trim() === text) input.value = "";
        if (state.awaiting) {
          clearTimeout(pendingTimer);
          pendingTimer = setTimeout(function () { state.awaiting = false; }, 30000);
        }
      } else {
        state.awaiting = false;
        if (!state.confirmation) display("notice", "Invio non riuscito", "Puoi riprovare.");
      }
    } catch (_) {
      state.awaiting = false;
      if (!state.confirmation) display("notice", "Invio non riuscito", "Puoi riprovare.");
    }
    finally { state.sending = false; }
  }
  $("btnSend").addEventListener("click", async function () {
    if (state.turnId) { try { await api().cancel_turn(state.turnId); } catch (_) {} }
    else await sendText();
  });
  input.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && !e.isComposing) {
      e.preventDefault();
      if (!state.turnId || state.confirmation) sendText();
    } else if (e.key === "ArrowUp" && !input.value && state.lastRequest) {
      e.preventDefault(); input.value = state.lastRequest; input.select();
    }
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { e.preventDefault(); try { api().mini_hide(); } catch (_) {} }
  });
  $("btnHide").addEventListener("click", function () { try { api().mini_hide(); } catch (_) {} });
  $("btnMic").addEventListener("click", async function () {
    try {
      if (state.running && state.micEnabled) await api().set_mic_enabled(false);
      else if (await api().set_mic_enabled(true)) { if (!state.running) await api().start(); }
    } catch (_) {}
  });
  $("btnMain").addEventListener("click", function () { try { api().show_main(); } catch (_) {} });
  $("btnCardClose").addEventListener("click", hideCard);
  $("screenPreview").addEventListener("click", screenPreview);
  $("btnRemoveScreen").addEventListener("click", function () { try { api().clear_screen_context(); } catch (_) {} });
  $("btnScreen").addEventListener("click", function () {
    if (state.screen) { screenPreview(); return; }
    $("btnScreen").classList.add("busy");
    try { api().capture_screen(input.value); } catch (_) { $("btnScreen").classList.remove("busy"); }
  });
  $("btnCopy").addEventListener("click", async function () {
    var text = body.textContent;
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) await navigator.clipboard.writeText(text);
      else {
        var field = document.createElement("textarea"); field.value = text;
        document.body.appendChild(field); field.select();
        var ok = document.execCommand("copy"); field.remove();
        if (!ok) throw new Error("copy");
      }
      $("btnCopy").textContent = "Copiato";
    } catch (_) { $("btnCopy").textContent = "Copia non riuscita"; }
    setTimeout(function () { $("btnCopy").textContent = "Copia"; }, 1600);
  });
  function resizeHandle(handle, horizontal) {
    var x, y, w, h, nextW, nextH, frame = 0, pointer;
    handle.addEventListener("pointerdown", function (e) {
      if (e.button !== 0) return;
      dragging = true; x = e.screenX; y = e.screenY; w = window.innerWidth; h = window.innerHeight;
      pointer = e.pointerId;
      try { handle.setPointerCapture(pointer); } catch (_) {}
      nextW = w; nextH = h; e.preventDefault(); e.stopPropagation();
    });
    handle.addEventListener("pointermove", function (e) {
      if (!dragging || e.pointerId !== pointer) return;
      nextW = Math.max(440, Math.min(1600, w + e.screenX - x));
      nextH = horizontal ? h : Math.max(160, Math.min(900, h + e.screenY - y));
      if (!frame) frame = requestAnimationFrame(function () {
        frame = 0;
        if (dragging) try { api().mini_resize(nextW, nextH); } catch (_) {}
      });
    });
    function finish(e) {
      if (!dragging || e.pointerId !== pointer) return;
      dragging = false;
      if (frame) { cancelAnimationFrame(frame); frame = 0; }
      if (!horizontal && state.mode) expandedHeight = Math.max(160, nextH - (contextVisible() ? 30 : 0));
      lastHeight = nextH;
      try {
        Promise.resolve(api().mini_resize(nextW, nextH)).then(function () {
          return api().mini_save_geometry(nextW, nextH, expandedHeight);
        });
      } catch (_) {}
      fit();
    }
    handle.addEventListener("pointerup", finish);
    handle.addEventListener("pointercancel", finish);
  }
  resizeHandle($("grip"), false); resizeHandle($("barResize"), true);
  window.addEventListener("pywebviewready", async function () {
    try {
      var st = await api().get_state();
      expandedHeight = (st.mini_geometry || {}).expanded_h || 260;
      state.lastRequest = st.last_user_message || "";
      state.lastAnswer = st.last_assistant_message || "";
      document.body.classList.toggle("reduce-motion", !!st.motion_preview);
      syncRunning(st.running, st.mic_enabled);
      if (st.turn_id) setTurn({ state: "start", id: st.turn_id });
      if (st.screen_context) state.screen = st.screen_context;
      updateContext();
      if (st.confirmation) confirm(st.confirmation);
      window.__miniFocus();
    } catch (_) {}
  });
  window.__miniDispatch = function (ev) {
    switch (ev.type) {
      case "motion_preview": document.body.classList.toggle("reduce-motion", !!ev.enabled); break;
      case "process":
        syncRunning(ev.running);
        if (!ev.running) { state.awaiting = false; clearTimeout(pendingTimer); }
        break;
      case "mic_state": syncRunning(state.running, ev.enabled); break;
      case "turn":
        if (ev.state === "start") { state.stream = ""; state.awaiting = false; clearTimeout(pendingTimer); }
        setTurn(ev); break;
      case "confirmation": confirm(ev); break;
      case "status":
        dot.className = "dot " + (ev.key === "confirmation" ? "confirmation" :
          ev.color === "red" || ev.key === "error" || ev.key === "turn_error" ? "error" :
          ev.color === "blue" ? "voice" : ev.color === "amber" || ev.color === "accent" ? "busy" :
          ev.color === "green" ? "ready" : "idle");
        dot.title = ev.title || "Phis";
        if (!state.confirmation && !state.mode && ["processing", "executing"].includes(ev.key))
          display("thinking", "Phis", "Phis sta pensando…");
        break;
      case "stream_reset": state.stream = ""; break;
      case "chat_delta":
        dot.classList.add("streaming"); state.stream += ev.text || "";
        if (!state.confirmation) {
          if (state.mode !== "answer") display("answer", "Risposta", state.stream);
          else { body.textContent = state.stream; body.scrollTop = body.scrollHeight; }
        }
        break;
      case "chat":
        if (ev.role === "user") state.lastRequest = ev.text || "";
        if (ev.role === "assistant") {
          state.lastAnswer = ev.text || ""; state.stream = "";
          if (!state.confirmation) display("answer", "Risposta", state.lastAnswer);
        }
        break;
      case "chat_reset": state.stream = state.lastAnswer = state.lastRequest = ""; if (!state.confirmation) hideCard(); break;
      case "screen_context":
        if (ev.busy) break;
        $("btnScreen").classList.remove("busy");
        state.screen = ev.ok ? ev : null;
        $("screenPreview").textContent = "Schermo allegato";
        updateContext(); break;
      case "screen_clear":
        state.screen = null;
        if (state.mode === "screen") hideCard();
        updateContext(); break;
      case "screen_analysis":
        state.analysis = ev.state === "start" || (ev.state === "done" && ["ocr", "vision"].includes(ev.mode));
        $("analysisBadge").hidden = !state.analysis;
        $("analysisBadge").hidden = !state.analysis;
        $("analysisBadge").textContent = ev.state === "start" ? "Analisi…" : ev.mode === "ocr" ? "OCR" : "Vision";
        clearTimeout(window.__analysisTimer);
        if (state.analysis && ev.state === "done") window.__analysisTimer = setTimeout(function () {
          state.analysis = false; $("analysisBadge").hidden = true; updateContext();
        }, 2200);
        updateContext(); break;
    }
  };
  (window.__miniEvents || []).forEach(window.__miniDispatch);
  window.__miniEvents = [];
})();
