(() => {
  if (window.self !== window.top) return;
  const czech = navigator.language.toLowerCase().startsWith("cs");
  const say = (english, cs) => czech ? cs : english;
  const heading = say("Message inbox", "Záznamník zpráv");
  document.documentElement.lang = czech ? "cs" : "en";
  document.title = heading;
  document.getElementById("mailbox-heading").textContent = heading;
  document.getElementById("mailbox-back").textContent = say("Back to Configuration", "Zpět do nastavení");
  const inbox = document.getElementById("received");
  const sent = document.getElementById("sent");
  const help = document.getElementById("mailbox-help");
  const folders = document.getElementById("folders");
  const back = document.getElementById("all-folders");
  inbox.textContent = say("Inbox", "Přijaté");
  sent.textContent = say("Sent", "Odeslané");
  folders.textContent = say("Conversations", "Konverzace");
  back.textContent = say("← All conversations", "← Všechny konverzace");
  let view = "list", selected = null, historyEnabled = false;
  const describe = () => {
    for (const [control, name] of [[inbox,"list"],[sent,"sent"],[folders,"folders"]]) {
      control.classList.toggle("active", view === name);
      control.setAttribute("aria-pressed", String(view === name));
    }
    sent.hidden = folders.hidden = !historyEnabled;
    back.hidden = view !== "folders" || !selected;
    document.getElementById("mailbox-heading").textContent =
      view === "folders" ? say("Conversations", "Konverzace") : view === "sent" ? say("Sent messages", "Odeslané zprávy") : heading;
    help.textContent = view === "folders" ? (selected ? "Oldest first · Play keeps your messages." :
      "Choose a gate to see messages in both directions.") : view === "sent" ?
      "Sent messages, images and last known delivery status. Messages stay until you delete them." :
      (historyEnabled
        ? say("Messages stay until you delete them.", "Zprávy zůstanou do ručního smazání.")
        : say("Messages are deleted after successful playback from the inbox.",
              "Po úplném přehrání ze záznamníku se zpráva smaže."));
  };
  describe();
  const list = document.getElementById("mailbox-messages");
  const notice = document.getElementById("mailbox-notice");
  async function loadImage(id, outgoing) {
    if (outgoing) {
      const result = await historyRequest("sent_image_read", id);
      return new Blob([Uint8Array.from(atob(result.image), c => c.charCodeAt(0))], {type:"image/webp"});
    }
    const response = await fetch("/stargate/do/spoken_messages_mailbox", {
      method:"POST", headers:{"Content-Type":"application/json","X-SG1-Spoken-Mailbox":"1"},
      body:JSON.stringify({action:"image_read",id}), cache:"no-store"
    });
    if (!response.ok) throw new Error(say("Image unavailable.", "Obrázek není dostupný."));
    return response.blob();
  }
  const refresh = document.getElementById("mailbox-refresh");
  refresh.textContent = say("Refresh", "Obnovit seznam");
  const dateFormat = new Intl.DateTimeFormat(czech ? "cs-CZ" : "en", { dateStyle: "medium", timeStyle: "short" });
  let pending = false;
  let playing = null;
  let loadRevision = 0;
  let renderedMessages = "";

  async function historyRequest(action, id, before) {
    const response = await fetch("/stargate/do/spoken_messages_launch", {
      method: "POST", cache: "no-store",
      headers: {"Content-Type":"application/json", "X-SG1-Spoken-Launch":"1", "X-SG1-Spoken-Composer":"1"},
      body: JSON.stringify({action, id, before}),
    });
    if (!response.ok) throw new Error(say("Sent history unavailable.", "Historie není dostupná."));
    return response.json();
  }

  async function request(action, id) {
    if (action === "list") action = "home_list";
    if (action === "sent") {
      const messages = [];
      let before, image_storage;
      do {
        const page = await historyRequest("sent", undefined, before);
        messages.push(...page.messages);
        before = page.next;
        image_storage = page.image_storage;
      } while (before);
      return {messages,image_storage};
    }
    const response = await fetch("/stargate/do/spoken_messages_mailbox", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-SG1-Spoken-Mailbox": "1" },
      body: JSON.stringify({ action, id }),
      cache: "no-store",
    });
    const data = await response.json();
    if (!response.ok) {
      const messages = {
        busy: say("The gate is dialing, connected, playing a message, or has audio disabled.", "Brána právě vytáčí, je spojená, přehrává zprávu nebo má vypnutý zvuk."),
        missing: say("This message is no longer in the inbox.", "Tato zpráva už v záznamníku není."),
      };
      throw new Error(messages[data.error] || say("The message inbox is temporarily unavailable.", "Záznamník je momentálně nedostupný."));
    }
    return data;
  }

  function button(label, style, action) {
    const element = document.createElement("button");
    element.type = "button";
    element.className = "btn btn-sm " + style;
    element.textContent = label;
    element.disabled = pending;
    element.addEventListener("click", action);
    return element;
  }

  async function load(quiet = false) {
    const revision = ++loadRevision;
    let data;
    if (view === "folders") {
      const [received, sentData] = await Promise.all([request("list"), request("sent").catch(() => null)]);
      if (!sentData) {
        if (revision === loadRevision) notice.textContent = "Sent history unavailable. Inbox is still available.";
        return;
      }
      data = {...received, messages:received.messages.concat(sentData.messages), sent_image_storage:sentData.image_storage};
    } else data = await request(view);
    if (revision !== loadRevision || (quiet && (pending || playing))) return;
    if (typeof data.history_enabled === "boolean") {
      historyEnabled = data.history_enabled;
      describe();
    }
    const storageNotice = document.getElementById("image-storage");
    const storage = [data.image_storage, data.sent_image_storage].filter(Boolean);
    const nearFull = storage.some(entry => entry.used + 100 * 1024 > entry.limit);
    storageNotice.hidden = !nearFull;
    storageNotice.textContent = nearFull ? say("Image storage is nearly full. Delete some images to free space.", "Úložiště obrázků je téměř plné. Uvolněte místo smazáním obrázků.") : "";
    if (quiet && list.querySelector("img")) return;
    const fingerprint = JSON.stringify(data);
    if (quiet && renderedMessages === fingerprint) return;
    renderedMessages = fingerprint;
    let messages = data.messages;
    let empty = view === "sent" ? "No sent messages yet." : say("The inbox is empty.", "Záznamník je prázdný.");
    if (view === "folders") {
      const groups = new Map();
      for (const m of messages) {
        // Display names can collide. A missing ID must never join someone else's thread.
        const key = m.peer_id ? "gate:" + m.peer_id : (m.sent_at ? "out:" : "in:") + m.id;
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key).push(m);
      }
      const time = m => Date.parse(m.sent_at || m.received_at);
      for (const group of groups.values()) group.sort((a,b) => time(a)-time(b));
      const latest = group => group[group.length-1];
      const title = group => {
        const m = latest(group);
        return (m.label || m.sender) + " · " + (m.peer_id || dateFormat.format(new Date(time(m))) + " · unverified");
      };
      if (!groups.has(selected)) {
        selected = null;
        describe();
        const rows = [...groups].sort((a,b) => time(latest(b[1])) - time(latest(a[1]))).map(([key, group]) => {
          const li = document.createElement("li");
          li.className = "list-group-item p-0";
          const open = button("", "w-100 text-start px-3 py-3", () => switchFolder("folders", key));
          const name = document.createElement("strong");
          name.className = "d-block fs-6 text-break";
          name.textContent = "📁 " + title(group);
          const meta = document.createElement("span");
          meta.className = "text-muted";
          const last = latest(group);
          const received = group.filter(m => !m.sent_at).length;
          meta.textContent = received + " received · " + (group.length - received) + " sent · " +
            dateFormat.format(new Date(time(last)));
          open.append(name,meta);
          li.append(open);
          return li;
        });
        list.replaceChildren(...rows);
        if (!notice.textContent || notice.textContent === "No conversations yet.")
          notice.textContent = rows.length ? "" : "No conversations yet.";
        return;
      }
      messages = groups.get(selected);
      document.getElementById("mailbox-heading").textContent = title(messages);
    }
    const rows = messages.map(message => {
      const outgoing = Boolean(message.sent_at);
      const image = message.kind === "image";

      const item = document.createElement("li");
      item.className = "list-group-item d-flex flex-wrap gap-2 align-items-center";
      if (view === "folders") {
        item.classList.add("rounded-3","border","mb-2",outgoing ? "ms-auto" : "me-auto");
        if (outgoing) item.classList.add("list-group-item-info");
        item.style.width = "94%";
      }
      const label = document.createElement("span");
      label.className = "me-auto";
      const details = image ? " · " + say("Image", "Obrázek") + " · " + message.width + " × " + message.height + " · " + Math.ceil(message.size / 1024) + " KiB" : " · Voice " + message.language.toUpperCase();
      label.textContent = outgoing
        ? (view === "folders" ? "You → " : "To ") + message.label + " · " + dateFormat.format(new Date(message.sent_at)) + details + " · " + message.state
        : message.sender + " · " + dateFormat.format(new Date(message.received_at))
        + details;
      const play = button(image ? say("View","Zobrazit") : say("Play", "Přehrát"), "btn-primary", () => {
        if (image) { showImage(item,message,play); return; }
        update("play",message.id,message);
      });
      const remove = button(say("Delete", "Smazat"), "btn-outline-danger", () => update("delete", message.id, message));
      play.disabled ||= !image && Boolean(data.playing);
      remove.disabled ||= !outgoing && message.id === data.playing;
      item.append(label);
      if (!outgoing || image) item.append(play);
      item.append(remove);
      if (!image && typeof message.body === "string") {
        const body = document.createElement("p");
        body.className = "w-100 mb-0 text-break";
        body.dir = "auto";
        body.lang = message.language;
        body.textContent = message.body;
        item.append(body);
      }
      return item;
    });
    const entries = document.createDocumentFragment();
    for (const row of rows) entries.append(row);
    list.replaceChildren(entries);

    if (!rows.length && !notice.textContent) notice.textContent = empty;
    if (rows.length && notice.textContent === empty) notice.textContent = "";
    if (data.playing && !playing) {
      playing = data.playing;
      window.setTimeout(checkPlayback, 1000);
    }
  }

  async function showImage(item,message,control) {
    control.disabled = true;
    try {
      const blob = await loadImage(message.id, Boolean(message.sent_at));
      const area = document.createElement("div");
      area.className = "w-100";
      const img = document.createElement("img");
      img.alt = message.sent_at ? "Sent image" : "Received image";
      img.style.cssText = "display:block;max-width:100%;max-height:480px;object-fit:contain;margin:.5rem auto";
      const url = URL.createObjectURL(blob);
      img.onload = img.onerror = () => URL.revokeObjectURL(url);
      img.src = url;
      area.append(img);
      if (!message.sent_at) area.append(button(say("Viewed","Zhlédnuto"),"btn-outline-primary",async()=>{
        try { await request("image_viewed",message.id); await load(); }
        catch(error) { notice.textContent=error.message; }
      }));
      item.append(area);
    } catch (error) {
      notice.textContent=error.message;
      control.disabled=false;
    }
  }

  async function checkPlayback() {
    try {
      const { status } = await request("status", playing);
      if (status === "playing") {
        window.setTimeout(checkPlayback, 1000);
        return;
      }
      playing = null;
      notice.textContent = status === "played" ? (historyEnabled
        ? say("Message played and kept.", "Zpráva přehrána a ponechána.")
        : say("Message played and deleted.", "Zpráva přehrána a smazána."))
        : status === "retained" ? say("Playback did not finish. The message is still in the inbox.", "Přehrání se nedokončilo. Zpráva zůstala v záznamníku.")
        : say("The inbox has been refreshed.", "Stav přehrání byl obnoven ze seznamu.");
      await load();
    } catch {
      playing = null;
      notice.textContent = say("Could not read the playback status. Refresh the inbox.", "Stav přehrávání se nepodařilo načíst. Obnov seznam.");
    }
  }

  async function update(action, id, message) {
    if (pending || (action === "play" && playing)) return;
    if (action === "delete" && !window.confirm(say("Delete this message?", "Smazat tuto zprávu?"))) return;
    ++loadRevision;
    pending = true;
    refresh.disabled = true;
    list.querySelectorAll("button").forEach(control => { control.disabled = true; });
    notice.textContent = "";
    try {
      if (action === "delete" && message.sent_at) await historyRequest("delete_sent", id);
      else if (action) await request(action, id);
      if (action === "play") {
        notice.textContent = say("Playing through the gate speaker…", "Přehrávám na bráně…");
        playing = id;
        window.setTimeout(checkPlayback, 1000);
      }
      if (action === "delete") notice.textContent = say("Message deleted.", "Zpráva smazána.");
    } catch (error) {
      notice.textContent = error.message;
    } finally {
      pending = false;
      refresh.disabled = false;
    }
    try {
      await load();
    } catch {
      if (!list.children.length) renderedMessages = "";
      notice.textContent = say("The message inbox is temporarily unavailable.", "Záznamník je momentálně nedostupný.");
    }
  }

  function switchFolder(next, key = null) {
    if (pending) return;
    view = next;
    selected = key;
    renderedMessages = "";
    list.replaceChildren();
    describe();
    update();
  }
  inbox.addEventListener("click", () => switchFolder("list"));
  sent.addEventListener("click", () => switchFolder("sent"));
  folders.onclick = back.onclick = () => switchFolder("folders");
  refresh.addEventListener("click", () => update());
  window.setInterval(() => {
    if (view !== "list") return;
    if (!document.hidden && !pending && !playing && !list.contains(document.activeElement)) {
      load(true).catch(() => {});
    }
  }, 8000);
  const conversation = new URLSearchParams(location.search).get("conversation");
  if (conversation) {
    load().then(() => {
      if (historyEnabled) switchFolder("folders", conversation);
      else notice.textContent = say("Conversation history is disabled.", "Historie konverzací je vypnutá.");
    }).catch(error => { notice.textContent = error.message; });
  } else update();
})();
