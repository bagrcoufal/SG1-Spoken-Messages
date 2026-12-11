(() => {
  if (window.self !== window.top) return;
  const czech = navigator.language.toLowerCase().startsWith("cs");
  const say = (english, cs) => czech ? cs : english;
  const heading = say("Message inbox", "Záznamník zpráv");
  document.documentElement.lang = czech ? "cs" : "en";
  document.title = heading;
  document.getElementById("mailbox-heading").textContent = heading;
  document.getElementById("mailbox-back").textContent = say("Back to Configuration", "Zpět do nastavení");
  document.getElementById("mailbox-help").textContent = say(
    "Messages play through the gate speaker. A message is deleted when playback from the inbox finishes.",
    "Zprávy se přehrávají z reproduktoru brány. Po úplném přehrání odsud se zpráva smaže.",
  );
  const list = document.getElementById("mailbox-messages");
  const notice = document.getElementById("mailbox-notice");
  const refresh = document.getElementById("mailbox-refresh");
  refresh.textContent = say("Refresh", "Obnovit seznam");
  const dateFormat = new Intl.DateTimeFormat(czech ? "cs-CZ" : "en", { dateStyle: "medium", timeStyle: "short" });
  let pending = false;
  let playing = null;

  async function request(action, id) {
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

  async function load() {
    const data = await request("list");
    const rows = data.messages.map(message => {
      const item = document.createElement("li");
      item.className = "list-group-item d-flex flex-wrap gap-2 align-items-center";
      const label = document.createElement("span");
      label.className = "me-auto";
      label.textContent = message.sender + " · " + dateFormat.format(new Date(message.received_at))
        + " · " + message.language.toUpperCase();
      const play = button(say("Play", "Přehrát"), "btn-primary", () => update("play", message.id));
      const remove = button(say("Delete", "Smazat"), "btn-outline-danger", () => update("delete", message.id));
      play.disabled ||= Boolean(data.playing);
      remove.disabled ||= message.id === data.playing;
      item.append(label, play, remove);
      return item;
    });
    const entries = document.createDocumentFragment();
    for (const row of rows) entries.append(row);
    list.replaceChildren(entries);
    if (!rows.length && !notice.textContent) notice.textContent = say("The inbox is empty.", "Záznamník je prázdný.");
    if (data.playing && !playing) {
      playing = data.playing;
      window.setTimeout(checkPlayback, 1000);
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
      notice.textContent = status === "played" ? say("Message played and deleted.", "Zpráva přehrána a smazána.")
        : status === "retained" ? say("Playback did not finish. The message is still in the inbox.", "Přehrání se nedokončilo. Zpráva zůstala v záznamníku.")
        : say("The inbox has been refreshed.", "Stav přehrání byl obnoven ze seznamu.");
      await load();
    } catch {
      playing = null;
      notice.textContent = say("Could not read the playback status. Refresh the inbox.", "Stav přehrávání se nepodařilo načíst. Obnov seznam.");
    }
  }

  async function update(action, id) {
    if (pending) return;
    if (action === "delete" && !window.confirm(say("Delete this message?", "Smazat tuto zprávu?"))) return;
    pending = true;
    refresh.disabled = true;
    list.querySelectorAll("button").forEach(control => { control.disabled = true; });
    notice.textContent = "";
    try {
      if (action) await request(action, id);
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
      list.replaceChildren();
      notice.textContent = say("The message inbox is temporarily unavailable.", "Záznamník je momentálně nedostupný.");
    }
  }

  refresh.addEventListener("click", () => update());
  update();
})();
