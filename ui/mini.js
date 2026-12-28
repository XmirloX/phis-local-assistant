(function () {
  "use strict";

  var BAR_H = 58, PAD = 0, GAP = 0, MIN_W = 380, MIN_H = BAR_H;
  var MAX_CARD_H = 170;

  var state = { running: false, screenAttached: false, screenInfo: null, previewOpen: false, streamText: "", cardOpen: false, turnId: null, confirmation: null, sending: false };
  var preferredHeight = window.innerHeight > BAR_H ? window.innerHeight : 0;
  var card = document.getElementById("card");
  var cardBody = document.getElementById("cardBody");
  var cardMeta = document.getElementById("cardMeta");
  var dot = document.querySelector(".dot");
  var input = document.getElementById("miniInput");
  var btnScreen = document.getElementById("btnScreen");

  function api() { return window.pywebview && window.pywebview.api; }

  /* ---------- dimensionamento dinamico ---------- */
  function desiredHeight() {
    var h = PAD + BAR_H;
    if (state.cardOpen) {
      var ch = Math.min(cardBody.scrollHeight + 34, MAX_CARD_H + 34); // body + actions
      h += GAP + Math.max(48, ch);
      if (preferredHeight) h = Math.max(h, preferredHeight);
    }
    return Math.round(h);
  }
  var resizeTimer = null;
  function fitWindow() {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(function () { requestAnimationFrame(function () {
      try { api().mini_resize(null, desiredHeight()); } catch (e) {}
    }); }, 30);
  }

  function setCard(open) {
    state.cardOpen = open;
    card.hidden = !open;
    document.getElementById("btnRemoveScreen").hidden = !state.previewOpen;
    fitWindow();
  }

  /* ---------- card content ---------- */
  function showThinking() {
    cardBody.className = "card-body typing";
    cardBody.textContent = "Phis sta pensando…";
    setCard(true);
  }
  function showAnswer(text) {
    state.previewOpen = false;
    cardMeta.hidden = true;
    cardBody.className = "card-body";
    cardBody.textContent = text || "";
    cardBody.scrollTop = cardBody.scrollHeight;
    setCard(true);
  }
  function showScreenPreview() {
    var info = state.screenInfo;
    if (!info) return;
    var src = { selection: "selezione", ocr: "OCR", vision: "Vision" }[info.source] || info.source || "";
    cardMeta.hidden = false;
    cardMeta.textContent =
      (info.window_title || "Finestra") + (src ? " · " + src : "") +
      " · proc: " + (info.process || "—") +
      (info.self_window ? " · ATTENZIONE: possibile Phis" : "");
    cardBody.className = "card-body";
    cardBody.textContent = info.text || "(nessun testo)";
    cardBody.scrollTop = 0;
    state.previewOpen = true;
    setCard(true);
  }
  function hideCard() {
    state.cardOpen = false;
    state.previewOpen = false;
    state.streamText = "";
    state.confirmation = null;
    cardMeta.hidden = true;
    card.hidden = true;
    fitWindow();
  }

  /* ---------- invio ---------- */
  async function send() {
    var text = input.value.trim();
    if (!text || state.sending) return;
    state.sending = true;
    var attach = state.screenAttached;
    try {
      if (await api().send_chat(text, attach)) {
        if (input.value.trim() === text) input.value = "";
        state.streamText = ""; state.previewOpen = false; cardMeta.hidden = true; showThinking();
      } else { cardBody.textContent = "Invio non riuscito. Riprova."; setCard(true); }
    } catch (e) { cardBody.textContent = "Invio non riuscito. Riprova."; setCard(true); }
    finally { state.sending = false; }
  }
  document.getElementById("btnSend").addEventListener("click", send);
  input.addEventListener("keydown", function (e) {
    if (e.key === "Enter") send();
    else if (e.key === "Escape") { try { api().mini_hide(); } catch (err) {} }
    e.stopPropagation();
  });

  /* ---------- pulsanti ---------- */
  document.getElementById("btnMic").addEventListener("click", function () {
    try { state.running ? api().stop() : api().start(); } catch (e) {}
  });
  btnScreen.addEventListener("click", function () {
    // Se c'e' gia' un contesto allegato, il click apre l'anteprima
    // invece di ricatturare; altrimenti avvia una nuova cattura.
    if (state.screenAttached && state.screenInfo) {
      if (state.cardOpen && state.previewOpen) hideCard();
      else showScreenPreview();
      return;
    }
    btnScreen.classList.add("busy");
    btnScreen.title = "Cattura in corso…";
    try { api().capture_screen(input.value || ""); } catch (e) {}
  });
  document.getElementById("btnMain").addEventListener("click", function () {
    try { api().show_main(); } catch (e) {}
  });
  document.getElementById("btnExpandChat").addEventListener("click", function () {
    try { api().show_main(); } catch (e) {}
  });
  document.getElementById("btnCardClose").addEventListener("click", hideCard);
  dot.addEventListener("click", function () { input.focus(); });

  /* ---------- maniglia resize ---------- */
  (function () {
    var grip = document.getElementById("grip");
    var dragging = false, startX = 0, startY = 0, startW = 0, startH = 0;
    grip.addEventListener("mousedown", function (e) {
      dragging = true;
      startX = e.screenX; startY = e.screenY;
      startW = window.innerWidth; startH = window.innerHeight;
      e.preventDefault(); e.stopPropagation();
    });
    document.addEventListener("mousemove", function (e) {
      if (!dragging) return;
      var w = Math.max(MIN_W, Math.min(1400, startW + (e.screenX - startX)));
      var h = Math.max(MIN_H, Math.min(800, startH + (e.screenY - startY)));
      try { api().mini_resize(Math.round(w), Math.round(h)); } catch (err) {}
    });
    document.addEventListener("mouseup", function () {
      if (!dragging) return;
      dragging = false;
      preferredHeight = state.cardOpen ? Math.round(window.innerHeight) : 0;
      try { api().mini_save_geometry(Math.round(window.innerWidth), Math.round(window.innerHeight)); } catch (err) {}
    });
  })();

  /* ---------- eventi backend ---------- */
  function syncRunning(running) {
    state.running = !!running;
    var btn = document.getElementById("btnMic");
    btn.classList.toggle("listening", state.running);
    btn.setAttribute("aria-pressed", String(state.running));
    btn.title = state.running ? "Ferma ascolto" : "Avvia ascolto";
  }
  function showConfirm(ev) {
    if (ev.state === "closed" && ev.id && state.confirmation && ev.id !== state.confirmation.id) return;
    state.confirmation = ev.state === "open" ? ev : null;
    var yes = document.getElementById("miniConfirm"), no = document.getElementById("miniReject");
    yes.hidden = no.hidden = !state.confirmation;
    if (state.confirmation) { cardBody.textContent = ev.preview; cardMeta.hidden = true; setCard(true); }
  }
  [true, false].forEach(function (approved) {
    document.getElementById(approved ? "miniConfirm" : "miniReject").addEventListener("click", async function () {
      if (!state.confirmation) return;
      var id = state.confirmation.id;
      try { if (await api().confirm_action(id, approved) && state.confirmation && state.confirmation.id === id) showConfirm({ state: "closed" }); }
      catch (e) {}
    });
  });
  document.getElementById("btnRemoveScreen").addEventListener("click", function () { try { api().clear_screen_context(); } catch (e) {} });
  document.getElementById("btnMiniStop").addEventListener("click", async function () {
    try { if (state.turnId) await api().cancel_turn(state.turnId); } catch (e) {}
  });
  function setTurn(ev) {
    if (ev.state === "start") state.turnId = ev.id;
    else if (state.turnId === ev.id) {
      state.turnId = null;
      dot.classList.remove("streaming");
    }
    document.getElementById("btnMiniStop").hidden = !state.turnId;
  }
  window.addEventListener("pywebviewready", async function () {
    try {
      var st = await api().get_state(); syncRunning(st.running);
      if (st.settings) document.body.classList.toggle("reduce-motion", !!st.settings.reduce_motion);
      if (st.turn_id) setTurn({ state: "start", id: st.turn_id });
      if (st.screen_context) {
        state.screenAttached = true; state.screenInfo = st.screen_context;
        btnScreen.classList.add("captured");
      }
      document.getElementById("shareBadge").hidden = !st.screen_share;
      if (st.confirmation) showConfirm(st.confirmation);
    } catch (e) {}
  });
  window.__miniDispatch = function (ev) {
    switch (ev.type) {
      case "status":
        dot.classList.toggle("active", ev.color === "green");
        dot.classList.toggle("busy", ev.key === "processing" || ev.key === "executing");
        if ((ev.key === "processing" || ev.key === "executing") && state.cardOpen) showThinking();
        break;
      case "process":
        syncRunning(ev.running);
        break;
      case "confirmation": showConfirm(ev); break;
      case "turn": setTurn(ev); break;
      case "stream_reset": state.streamText = ""; break;
      case "chat_delta":
        dot.classList.add("streaming");
        state.streamText += ev.text || "";
        if (state.cardOpen) { cardBody.className = "card-body"; cardBody.textContent = state.streamText; cardBody.scrollTop = cardBody.scrollHeight; }
        break;
      case "chat":
        if (ev.role === "assistant") {
          state.streamText = "";
          showAnswer(ev.text || "");
        }
        break;
      case "chat_reset":
        hideCard(); state.screenAttached = false;
        break;
      case "screen_context":
        if (ev.busy) break;
        btnScreen.classList.remove("busy");
        if (ev.ok) {
          state.screenAttached = true;
          state.screenInfo = ev;
          btnScreen.classList.add("captured");
          var n = String(ev.text || "").length;
          btnScreen.title = "Schermo allegato: " + (ev.process || ev.window_title || "") +
            " (" + n + " car.) — clicca per anteprima";
        } else {
          if (!ev.busy) {
            state.screenAttached = false;
            state.screenInfo = null;
            btnScreen.classList.remove("captured");
            btnScreen.title = "Leggi la finestra usata di recente";
          }
        }
        break;
      case "screen_share":
        document.getElementById("shareBadge").hidden = !ev.active;
        break;
      case "screen_analysis": {
        var ab = document.getElementById("analysisBadge");
        clearTimeout(window.__analysisTimer);
        if (!ev || ev.state === "idle") {
          ab.hidden = true; ab.className = "analysis-badge";
        } else if (ev.state === "start") {
          ab.hidden = false; ab.className = "analysis-badge busy";
          ab.textContent = "Analisi…";
        } else if (ev.mode === "ocr" || ev.mode === "vision") {
          ab.hidden = false; ab.className = "analysis-badge " + ev.mode;
          ab.textContent = ev.mode === "ocr" ? "OCR" : "Vision";
          window.__analysisTimer = setTimeout(function () {
            ab.hidden = true; ab.className = "analysis-badge";
          }, 2200);
        } else {
          ab.hidden = true; ab.className = "analysis-badge";
        }
        break;
      }
      case "screen_clear":
        state.screenAttached = false;
        state.screenInfo = null;
        state.previewOpen = false;
        btnScreen.classList.remove("captured");
        btnScreen.title = "Leggi la finestra usata di recente";
        break;
    }
  };

  var queued = window.__miniEvents || [];
  window.__miniEvents = [];
  queued.forEach(window.__miniDispatch);
})();
