(() => {
  if (window.self !== window.top) return;
  const toolbar = document.getElementById("home-spoken-toolbar");
  const center = document.getElementById("home-spoken-center");
  const read = document.getElementById("home-spoken-read");
  const composer = document.getElementById("home-spoken-composer");
  const imagePanel = document.getElementById("home-image-panel");
  const imageButton = toolbar.querySelector("[data-images]");
  let imageOpen = false;
  const received = read.querySelector("[data-received-image]");
  const replyButton = read.querySelector("[data-reply]");
  let displayed = null, loadingImage = null, imageURL = null, handledRequest = null;
  async function displayImage(entry) {
    if (displayed !== entry.id) {
      if (loadingImage === entry.id) return;
      loadingImage = entry.id;
      received.removeAttribute("src");
      try {
        const response = await fetch("/stargate/do/spoken_messages_mailbox", {
          method:"POST", headers:{"Content-Type":"application/json","X-SG1-Spoken-Mailbox":"1"},
          body:JSON.stringify({action:"image_read",id:entry.id}),cache:"no-store"
        });
        if (!response.ok) throw new Error("Image unavailable.");
        const blob = await response.blob();
        if (message?.id !== entry.id) return;
        if (imageURL) URL.revokeObjectURL(imageURL);
        imageURL = URL.createObjectURL(blob);
        received.src = imageURL;
        await received.decode();
        if (message?.id !== entry.id) return;
        displayed = entry.id;
      } finally { if (loadingImage === entry.id) loadingImage = null; }
    }
    if (entry.requested_at && entry.requested_at !== handledRequest && gateIdle && !composing && !imageOpen) {
      await mailbox("image_viewed",entry.id);
      handledRequest = entry.requested_at;
      entry.heard = 1;
    }
  }
  const sendButton = toolbar.querySelector("[data-send]");
  const inboxButton = toolbar.querySelector("[data-inbox]");
  const muteButton = toolbar.querySelector("[data-mute]");
  const toolbarStatus = toolbar.querySelector("[role=status]");
  const listenButton = read.querySelector("[data-listen]");
  const readStatus = read.querySelector("[role=status]");
  const dateFormat = new Intl.DateTimeFormat(undefined, {dateStyle: "short", timeStyle: "short"});
  const border = document.querySelector(".border");
  // Convert the rendered SVG circle back to coordinates inside the scaled frame.
  function installMessageLayout(border, toolbar, center) {
    const circles = border.querySelectorAll(".ring-3 .sg1-ring-border");
    const svg = border.querySelector(".ring-3 svg");
    if (!svg) return () => {};
    function ringBounds() {
      if (circles.length >= 2) {
        return [circles[0].getBoundingClientRect(), circles[1].getBoundingClientRect()];
      }
      // Stock Retro may draw the ring with paths instead of named circles.
      const box = svg.getBoundingClientRect();
      const view = svg.viewBox.baseVal;
      if (!view.width || !view.height) return [{width: 0, height: 0}, {bottom: 0}];
      const scale = Math.min(box.width / view.width, box.height / view.height);
      const x = box.left + box.width / 2 + (336.5 - view.x - view.width / 2) * scale;
      const y = box.top + box.height / 2 + (335.5 - view.y - view.height / 2) * scale;
      const bounds = radius => ({
        left: x - radius * scale, top: y - radius * scale,
        width: 2 * radius * scale, height: 2 * radius * scale,
        bottom: y + radius * scale,
      });
      return [bounds(251), bounds(281.5)];
    }
    document.body.append(toolbar);
    let pending = false;
    function fit() {
      pending = false;
      const frame = border.getBoundingClientRect();
      const [ring, rim] = ringBounds();
      if (!border.offsetWidth || !border.offsetHeight || !ring.width || !ring.height) return;
      // The DOM rectangles include Fill Screen scaling. The panel uses local CSS pixels.
      const sx = frame.width / border.offsetWidth;
      const sy = frame.height / border.offsetHeight;
      if (!(sx > 0 && sy > 0)) return;
      const x = (ring.left + ring.width / 2 - frame.left) / sx - border.clientLeft;
      const y = (ring.top + ring.height / 2 - frame.top) / sy - border.clientTop;
      const diameter = Math.min(ring.width / sx, ring.height / sy);
      Object.assign(center.style, {
        left: x + "px", top: y + "px",
        width: diameter * 0.76 + "px", maxHeight: diameter * 0.64 + "px",
        fontSize: Math.min(16, diameter * 0.041) + "px",
      });
      // Position in viewport coordinates, outside the scaled and clipped frame.
      const viewportWidth = document.documentElement.clientWidth;
      const width = Math.min(600, Math.max(260, rim.width * 1.15), viewportWidth - 8);
      const left = Math.max(width / 2 + 4, Math.min(viewportWidth - width / 2 - 4, rim.left + rim.width / 2));
      Object.assign(toolbar.style, {
        position: "fixed", left: left + "px", width: width + "px", fontSize: "13px",
      });
      const height = toolbar.offsetHeight;
      const above = rim.top - height - 27;
      const top = Math.max(4, above);
      toolbar.style.top = top + "px";
    }
    function schedule() {
      if (!pending) {
        pending = true;
        requestAnimationFrame(fit);
      }
    }
    new MutationObserver(schedule).observe(border, {attributes: true, attributeFilter: ["style", "class"]});
    if (typeof ResizeObserver !== "undefined") new ResizeObserver(schedule).observe(border);
    window.addEventListener("resize", schedule);
    window.addEventListener("scroll", schedule, {passive: true});
    window.visualViewport?.addEventListener("resize", schedule);
    schedule();
    return schedule;
  }
  const fitMessages = installMessageLayout(border, toolbar, center);
  let dismissed;
  try {
    dismissed = new Set(JSON.parse(localStorage.getItem("sg1-home-dismissed-messages")) || []);
  } catch {
    dismissed = new Set();
  }
  let message;
  let mutedUntil = null;
  let gateIdle = false;
  let listening = false;
  let mailboxBusy = false;

  async function mailbox(action, id) {
    const response = await fetch("/stargate/do/spoken_messages_mailbox", {
      method: "POST",
      headers: {"Content-Type": "application/json", "X-SG1-Spoken-Mailbox": "1"},
      body: JSON.stringify({action, id}),
      cache: "no-store",
    });
    if (!response.ok) throw new Error("The inbox is temporarily unavailable.");
    return response.json();
  }

  function isIdle(status) {
    return status?.wormhole_active === false && !status.black_hole_connected
      && !status.extended_sequence_stage
      && status.address_buffer_incoming?.length === 0
      && status.address_buffer_outgoing?.length === 0
      && !status.incoming_visual_symbols?.length;
  }

  function render() {
    read.hidden = !gateIdle || composing || imageOpen || !message || (dismissed.has(message.id) && !message.requested_at);
    const isImage = message?.kind === "image";
    received.hidden = !isImage;
    read.querySelector("[data-body]").hidden = isImage;
    listenButton.textContent = isImage ? "Viewed" : "Play";
    replyButton.hidden = isImage;
    if (isImage && !read.hidden) displayImage(message).catch(error => {readStatus.textContent=error.message;});
    composer.hidden = !gateIdle || !composing || imageOpen;
    imagePanel.hidden = !gateIdle || !imageOpen;
    center.hidden = read.hidden && composer.hidden && imagePanel.hidden;
    border.classList.toggle("home-spoken-writing", !composer.hidden || !imagePanel.hidden);
    imageButton.disabled = !gateIdle || sending;
    const key = document.querySelector(".keyboard .symbol-0");
    if (key) {
      key.classList.toggle("home-spoken-send-ready", Boolean(canSend() || (imageOpen && window.sg1SendImageReady?.())));
      if (!composer.hidden || !imagePanel.hidden) key.setAttribute("aria-label", "Send message");
      else key.removeAttribute("aria-label");
    }
    sendButton.disabled = !gateIdle;
    sendButton.hidden = !composer.hidden;
    border.classList.toggle("home-spoken-visible", !center.hidden);
    fitMessages();
    listenButton.disabled = listening || mailboxBusy;
  }

  function showMessage(entry) {
    if (message?.id !== entry?.id) readStatus.textContent = "";
    message = entry;
    if (entry) {
      read.querySelector("[data-sender]").textContent = entry.sender;
      read.querySelector("[data-date]").textContent = dateFormat.format(new Date(entry.received_at));
      const body = read.querySelector("[data-body]");
      body.textContent = entry.body || "";
      body.lang = entry.language || "";
    }
  }

  function showMute(value) {
    mutedUntil = value;
    muteButton.textContent = mutedUntil ? "Unmute messages" : "Mute until morning";
    muteButton.setAttribute("aria-pressed", String(Boolean(mutedUntil)));
    toolbarStatus.textContent = mutedUntil ? "Messages muted until 7:00 AM" : "";
  }

  let refreshSequence = 0;
  async function refresh() {
    const sequence = ++refreshSequence;
    try {
      const result = await mailbox("home_list");
      if (sequence !== refreshSequence) return;
      const unread = result.messages.filter(entry => entry.heard !== 1 && entry.heard !== true);
      inboxButton.textContent = unread.length ? `Inbox (${unread.length})` : "Inbox";
      const requested = result.messages.find(entry => entry.kind === "image" && entry.requested_at && entry.requested_at !== handledRequest);
      if (requested && gateIdle && !composing && !imageOpen) {
        dismissed.delete(requested.id);
        showMessage(requested);
      } else if (!(message?.kind === "image" && message.heard && displayed === message.id && !dismissed.has(message.id))) {
        showMessage(unread.find(entry => !dismissed.has(entry.id)));
      }
      showMute(result.muted_until);
      mailboxBusy = Boolean(result.playing);
      render();
    } catch {
      if (sequence === refreshSequence) toolbarStatus.textContent = "The inbox is temporarily unavailable.";
    }
  }

  function dismissMessage() {
    if (!message) return;
    dismissed.add(message.id);
    try {
      localStorage.setItem("sg1-home-dismissed-messages", JSON.stringify([...dismissed].slice(-500)));
    } catch {
      // This tab can still dismiss a message when browser storage is unavailable.
    }
    render();
    refresh();
  }

  const {recipient, language, message: draft, translator, source_language: sourceLanguage} = composer.elements;
  const close = composer.querySelector("[data-close]");
  const composeStatus = composer.querySelector("[role=status]");
  const sourceLabel = composer.querySelector("[data-source-language]");
  const note = composer.querySelector("[data-translation-note]");
  const languageNames = new Intl.DisplayNames(["en"], {type: "language"});
  let availableGates = [];
  let translators = {};
  let currentRequest;
  let composing = false;
  let loading = false;
  let checkingSend = false;
  let sending = false;
  const errors = {
    pairing_required: "Enable and pair Spoken Messages first.",
    recipient_unavailable: "The recipient is no longer available.",
    recipient_language_unsupported: "The recipient no longer accepts this language.",
    translation_busy: "The translator is busy. Try again shortly.",
    translation_too_long: "The translation exceeds 300 characters. Shorten your message.",
    unsupported_translation_language: "This OPUS-MT translation direction is unavailable.",
    translation_not_configured: "This translator is not configured.",
    translation_unavailable: "Translation failed. Your draft is still here.",
  };

  async function composeRequest(action, data = {}) {
    const response = await fetch("/stargate/do/spoken_messages_launch", {
      method: "POST",
      headers: {"Content-Type": "application/json", "X-SG1-Spoken-Launch": "1", "X-SG1-Spoken-Composer": "1"},
      body: JSON.stringify({action, ...data}),
      cache: "no-store",
      signal: AbortSignal.timeout(28000),
    });
    const result = await response.json();
    if (!response.ok) {
      const error = new Error(errors[result.error] || "The messaging service is unavailable.");
      error.definitive = response.status < 500 && result.error !== "request_id_conflict";
      throw error;
    }
    return result;
  }

  function showTranslators() {
    const previous = translator.value;
    translator.replaceChildren(new Option("Do not translate", "none"));
    if (translators.gpt?.includes(language.value)) {
      translator.add(new Option("GPT (online)", "gpt"));
    }
    const previousSource = sourceLanguage.value;
    const sources = [...new Set((translators.opus ?? [])
      .map(value => value === "en" ? ["cs", "en"] : value.split("-"))
      .filter(([, target]) => target === language.value)
      .map(([source]) => source))];
    sourceLanguage.replaceChildren(...sources.map(source => new Option(languageNames.of(source), source)));
    if (sources.length > 1) {
      sourceLanguage.prepend(new Option("Choose the language you wrote in", ""));
      sourceLanguage.value = "";
    }
    if (sources.includes(previousSource)) sourceLanguage.value = previousSource;
    if (sources.length) translator.add(new Option("OPUS-MT (offline)", "opus"));
    if (Array.from(translator.options).some(option => option.value === previous)) {
      translator.value = previous;
    }
    showTranslationNote();
  }

  function showTranslationNote() {
    sourceLabel.hidden = translator.value !== "opus";
    sourceLanguage.required = translator.value === "opus";
    note.textContent = translator.value === "gpt"
      ? "Your text will be sent to OpenAI for translation when you press Send."
      : "";
    note.hidden = !note.textContent;
    render();
  }

  function showLanguages() {
    const previous = language.value;
    const gate = availableGates.find(entry => entry.id === recipient.value);
    const codes = gate?.languages ?? (gate ? ["en", "cs"] : []);
    language.replaceChildren(...codes.map(code => new Option(languageNames.of(code), code)));
    if (codes.includes(previous)) language.value = previous;
    showTranslators();
    render();
  }

  function canSend() {
    const text = draft.value.trim().replace(/\s+/gu, " ");
    return composing && gateIdle && !sending && !loading && recipient.value && language.value &&
      text && [...text].length <= 300 && (translator.value !== "opus" || sourceLanguage.value);
  }

  async function loadComposer(reply) {
    if (loading || sending) return;
    loading = true;
    const previous = recipient.value;
    recipient.replaceChildren(new Option("Choose a recipient", ""));
    showLanguages();
    composeStatus.textContent = "Loading recipients…";
    try {
      const result = await composeRequest("recipients");
      availableGates = result.recipients;
      translators = result.translators ?? {};
      for (const gate of availableGates) {
        const option = new Option(gate.label + (gate.busy ? " · Busy" : ""), gate.id);
        option.disabled = gate.busy;
        recipient.add(option);
        if (!gate.busy && gate.id === previous) recipient.value = previous;
      }
      if (reply) {
        const match = availableGates.find(gate => !gate.busy && gate.id === reply.peer_id);
        const names = availableGates.filter(gate => !gate.busy && gate.label === reply.sender);
        const target = match || (names.length === 1 ? names[0] : null);
        if (target) recipient.value = target.id;
      }
      showLanguages();
      composeStatus.textContent = "";
    } catch (error) {
      availableGates = [];
      translators = {};
      showLanguages();
      composeStatus.textContent = error.message;
    } finally {
      loading = false;
      render();
    }
  }

  function openComposer(reply) {
    if (!gateIdle) return;
    imageOpen = false;
    composing = true;
    render();
    draft.focus();
    loadComposer(reply);
  }
  imageButton.addEventListener("click", () => {
    if (!gateIdle || sending) return;
    composing = false; imageOpen = true; render(); window.sg1RefreshImages();
  });
  imagePanel.querySelector("[data-image-close]").addEventListener("click", () => {imageOpen=false;render();});
  document.addEventListener("sg1-image-state", render);
  document.addEventListener("sg1-image-delivered", () => {imageOpen=false;render();refresh();});
  sendButton.addEventListener("click", () => openComposer());
  read.querySelector("[data-reply]").addEventListener("click", () => openComposer(message));
  composer.querySelector("[data-recipients]").addEventListener("click", () => loadComposer());
  draft.addEventListener("input", render);
  sourceLanguage.addEventListener("change", render);
  recipient.addEventListener("change", showLanguages);
  language.addEventListener("change", showTranslators);
  translator.addEventListener("change", showTranslationNote);
  close.addEventListener("click", () => {
    if (!sending) { composing = false; render(); }
  });
  composer.addEventListener("submit", event => event.preventDefault());
  async function deliverDraft() {
    const text = draft.value.trim().replace(/\s+/gu, " ");
    if (!canSend()) return;
    const source = {recipient: recipient.value, language: language.value, text};
    const provider = translator.value;
    const inputLanguage = provider === "opus" ? sourceLanguage.value : undefined;
    const snapshot = JSON.stringify({...source, provider, inputLanguage});
    sending = true;
    for (const control of [recipient, language, draft, translator, sourceLanguage, close]) control.disabled = true;
    render();
    let submitted = false;
    try {
      if (currentRequest?.snapshot !== snapshot) {
        let outgoing = text;
        if (provider !== "none") {
          composeStatus.textContent = "Translating…";
          outgoing = (await composeRequest("translate", {
            text, language: source.language, provider, source_language: inputLanguage,
          })).text;
          if (typeof outgoing !== "string" || !outgoing.trim() || [...outgoing].length > 300) {
            throw new Error("The translation is empty or too long. Your draft is still here.");
          }
        }
        const id = Array.from(crypto.getRandomValues(new Uint8Array(16)),
          byte => byte.toString(16).padStart(2, "0")).join("");
        currentRequest = {snapshot, payload: {...source, text: outgoing, id}};
      }
      if (!gateIdle || !composing) {
        composeStatus.textContent = "The gate is busy. Your draft is still here.";
        return;
      }
      const payload = currentRequest.payload;
      composeStatus.textContent = "Sending…";
      submitted = true;
      let result = await composeRequest("send", payload);
      for (let poll = 0; poll < 50 && !result.done; poll++) {
        composeStatus.textContent = "Delivery status: " + result.status;
        await new Promise(resolve => setTimeout(resolve, 4000));
        result = await composeRequest("status", {id: payload.id});
      }
      composeStatus.textContent = "Delivery status: " + result.status;
      if (result.done) {
        currentRequest = null;
        if (result.status === "accepted") draft.value = "";
      }
    } catch (error) {
      if (submitted && error.definitive) currentRequest = null;
      composeStatus.textContent = submitted && !error.definitive
        ? "Delivery is unconfirmed. Retry the same draft to check the same message."
        : error.message;
    } finally {
      sending = false;
      for (const control of [recipient, language, draft, translator, sourceLanguage, close]) control.disabled = false;
      render();
    }
  }

  document.addEventListener("retro-centre-press", async event => {
    if (imageOpen && gateIdle) {
      event.preventDefault();
      if (window.sg1SendImageReady?.()) window.sg1SendImage();
      return;
    }
    if (!composing || !gateIdle) return;
    event.preventDefault();
    if (!canSend() || checkingSend) return;
    checkingSend = true;
    render();
    try {
      const response = await fetch("/stargate/get/dialing_status", {cache: "no-store"});
      if (!response.ok) throw new Error();
      if (!isIdle(await response.json())) {
        gateIdle = false;
        render();
        event.detail.dial();
        return;
      }
      await deliverDraft();
    } catch {
      composeStatus.textContent = "Could not verify the gate status.";
    } finally {
      checkingSend = false;
      render();
    }
  });
  toolbar.addEventListener("keydown", event => event.stopPropagation());
  center.addEventListener("keydown", event => {
    event.stopPropagation();
    if (event.key === "Escape" && !sending) {
      if (imageOpen) { imageOpen = false; render(); }
      else if (composing) { composing = false; render(); }
      else dismissMessage();
    }
  });
  read.querySelector("[data-dismiss]").addEventListener("click", dismissMessage);
  listenButton.addEventListener("click", async () => {
    if (!message || !gateIdle || listening) return;
    if (message.kind === "image") {
      try { await mailbox("image_viewed",message.id); dismissMessage(); }
      catch (error) { readStatus.textContent=error.message; }
      return;
    }
    const id = message.id;
    listening = true;
    render();
    try {
      await mailbox("listen", id);
      readStatus.textContent = "Playing through the gate speaker…";
      for (let attempt = 0; attempt < 80; attempt++) {
        await new Promise(resolve => setTimeout(resolve, 1000));
        const {status} = await mailbox("status", id);
        if (status !== "playing") {
          if (message?.id === id) readStatus.textContent = status === "listened" ? "Playback finished." : "Playback did not finish.";
          return;
        }
      }
      if (message?.id === id) readStatus.textContent = "Could not verify that playback finished.";
    } catch (error) {
      if (message?.id === id) readStatus.textContent = error.message;
    } finally {
      listening = false;
      refresh();
    }
  });

  muteButton.addEventListener("click", async () => {
    muteButton.disabled = true;
    ++refreshSequence;
    try {
      const result = await mailbox(mutedUntil ? "unmute" : "mute_until_morning");
      showMute(result.muted_until);
    } catch (error) {
      toolbarStatus.textContent = error.message;
    } finally {
      muteButton.disabled = false;
    }
  });

  document.addEventListener("retro-gate-status", event => {
    const wasIdle = gateIdle;
    gateIdle = isIdle(event.detail);
    if (gateIdle !== wasIdle) {
      if (!gateIdle && center.contains(document.activeElement)) document.activeElement.blur();
      render();
      if (gateIdle) refresh();
    }
  });

  render();
  refresh();
  setInterval(() => {
    if (!document.hidden && !muteButton.disabled) refresh();
  }, 4000);
})();
