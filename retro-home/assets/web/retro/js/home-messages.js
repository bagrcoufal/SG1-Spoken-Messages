(() => {
  if (window.self !== window.top) return;
  const toolbar = document.getElementById("home-spoken-toolbar");
  const center = document.getElementById("home-spoken-center");
  const read = document.getElementById("home-spoken-read");
  const composer = document.getElementById("home-spoken-composer");
  const composeButton = toolbar.querySelector("[data-compose]");
  const inboxButton = toolbar.querySelector("[data-inbox]");
  const muteButton = toolbar.querySelector("[data-mute]");
  const toolbarStatus = toolbar.querySelector("[role=status]");
  const listenButton = read.querySelector("[data-listen]");
  const readStatus = read.querySelector("[role=status]");
  const dateFormat = new Intl.DateTimeFormat("en-US", {dateStyle: "short", timeStyle: "short"});
  const border = document.querySelector(".border");
  border.after(toolbar);
  let dismissed;
  try {
    dismissed = new Set(JSON.parse(localStorage.getItem("sg1-home-dismissed-messages")) || []);
  } catch {
    dismissed = new Set();
  }
  let message;
  let mutedUntil = null;
  let gateIdle = false;
  let writing = false;
  let listening = false;
  let checkingSend = false;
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
    const composing = gateIdle && writing;
    read.hidden = !gateIdle || writing || !message || dismissed.has(message.id);
    composer.hidden = !composing;
    center.hidden = read.hidden && composer.hidden;
    border.classList.toggle("home-spoken-visible", !center.hidden);
    border.classList.toggle("home-spoken-writing", composing);
    const key = document.querySelector(".keyboard .symbol-0");
    key?.classList.toggle("home-spoken-send-ready", composer.dataset.ready === "true");
    if (composing) key?.setAttribute("title", "Send message");
    else key?.removeAttribute("title");
    composeButton.disabled = !gateIdle;
    composeButton.textContent = writing && !composing ? "Resume draft" : "Compose message";
    composeButton.hidden = composing;
    listenButton.disabled = listening || mailboxBusy;
  }

  function showMessage(entry) {
    if (message?.id !== entry?.id) readStatus.textContent = "";
    message = entry;
    if (entry) {
      read.querySelector("[data-sender]").textContent = entry.sender;
      read.querySelector("[data-date]").textContent = dateFormat.format(new Date(entry.received_at));
      const body = read.querySelector("[data-body]");
      body.textContent = entry.body;
      body.lang = entry.language;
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
      const unread = result.messages.filter(entry => !dismissed.has(entry.id));
      inboxButton.textContent = unread.length ? `Inbox (${unread.length})` : "Inbox";
      showMessage(unread[0]);
      showMute(result.muted_until);
      mailboxBusy = Boolean(result.playing);
      render();
    } catch {
      if (sequence === refreshSequence) toolbarStatus.textContent = "The inbox is temporarily unavailable.";
    }
  }

  function compose(open, sender) {
    writing = open;
    render();
    composer.dispatchEvent(new CustomEvent("spoken-compose", {detail: {visible: open, sender}}));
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

  composeButton.addEventListener("click", () => compose(true));
  toolbar.addEventListener("keydown", event => event.stopPropagation());
  center.addEventListener("keydown", event => {
    event.stopPropagation();
    if (event.key === "Escape" && !composer.dataset.sending) {
      if (writing) compose(false);
      else dismissMessage();
    }
  });
  read.querySelector("[data-dismiss]").addEventListener("click", dismissMessage);
  read.querySelector("[data-reply]").addEventListener("click", () => {
    const sender = message?.sender;
    dismissMessage();
    compose(true, sender);
  });
  composer.querySelector("[data-cancel]").addEventListener("click", () => compose(false));
  listenButton.addEventListener("click", async () => {
    if (!message || !gateIdle || listening) return;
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
  new MutationObserver(render).observe(composer, {attributes: true, attributeFilter: ["data-ready"]});

  document.addEventListener("retro-centre-press", async event => {
    if (!writing || !gateIdle) return;
    event.preventDefault();
    if (checkingSend) return;
    checkingSend = true;
    try {
      const response = await fetch("/stargate/get/dialing_status", {cache: "no-store"});
      if (!response.ok) throw new Error("The gate is temporarily unavailable.");
      if (!isIdle(await response.json())) {
        gateIdle = false;
        render();
        event.detail.dial();
        return;
      }
      if (!writing || !gateIdle || composer.dataset.ready !== "true") return;
      composer.dataset.sendAllowed = "true";
      composer.dispatchEvent(new Event("spoken-send"));
      delete composer.dataset.sendAllowed;
    } catch (error) {
      toolbarStatus.textContent = error.message;
    } finally {
      checkingSend = false;
    }
  });

  render();
  refresh();
  setInterval(() => {
    if (!document.hidden && !muteButton.disabled) refresh();
  }, 4000);
})();
