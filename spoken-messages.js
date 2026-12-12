/* Launch the community sender from the original SG1 Configuration page. */
(() => {
  const form = document.getElementById("config");
  if (!form) return;

  const czech = navigator.language.toLowerCase().startsWith("cs");
  const inbox = document.createElement("a");
  inbox.href = "/spoken-mailbox.htm";
  inbox.className = "btn btn-outline-primary me-2";
  inbox.textContent = czech ? "Záznamník zpráv" : "Message inbox";
  form.before(inbox);

  const button = document.createElement("button");
  button.type = "button";
  button.textContent = "Send a message";
  button.className = "btn btn-primary";
  button.hidden = true;
  form.before(button);
  const status = document.createElement("p");
  status.setAttribute("role", "status");
  button.after(status);

  const request = (action, data) => fetch("/stargate/do/spoken_messages_" + action, {
    method: "POST",
    headers: {"X-SG1-Spoken-Launch": "1", ...(data && {"Content-Type": "application/json"})},
    body: data ? JSON.stringify(data) : undefined,
    cache: "no-store",
  });

  button.addEventListener("click", async () => {
    const tab = window.open("about:blank", "_blank");
    if (!tab) {
      status.textContent = "Allow pop-ups for this page to open the message sender.";
      return;
    }
    status.textContent = "";
    tab.document.title = "Send a message";
    tab.document.body.textContent = "Signing in as this gate…";
    try {
      let response = await request("launch");
      if (response.status === 409 && (await response.json()).error === "pairing_required") {
        const invite = window.prompt("Paste the one-time invitation for this gate.");
        if (!invite?.trim()) {
          tab.close();
          return;
        }
        const paired = await request("pair", {invite: invite.trim()});
        if (!paired.ok) throw new Error("Pairing failed. Check your invitation and the gate's registered address.");
        for (let attempt = 0; attempt < 4; attempt++) {
          response = await request("launch");
          if (response.ok) break;
          await new Promise(resolve => setTimeout(resolve, 750));
        }
      }
      if (!response.ok) throw new Error("Gate authorization unavailable");
      const {url, ticket} = await response.json();
      const target = new URL(url);
      if (target.protocol !== "https:" || target.username || target.password ||
          !/^[a-f0-9]{64}$/.test(ticket)) throw new Error("Invalid authorization");
      const handoff = tab.document.createElement("form");
      handoff.method = "post";
      handoff.action = target.href;
      for (const [name, value] of Object.entries({action: "gate_login", ticket, settings_origin: window.location.origin})) {
        const input = tab.document.createElement("input");
        input.type = "hidden";
        input.name = name;
        input.value = value;
        handoff.append(input);
      }
      tab.document.body.append(handoff);
      tab.opener = null;
      handoff.submit();
    } catch (error) {
      if (!tab.closed) tab.close();
      status.textContent = error.message.startsWith("Pairing failed.") ? error.message : "This gate could not sign in. Check that the community bridge is running and that this address is configured as the local SG1 origin.";
    }
  });

  window.jQuery(document).on("ajaxComplete", (_event, xhr, request) => {
    const { pathname } = new URL(request.url, window.location.href);
    const data = xhr.responseJSON;
    if (!data) return;
    if (pathname === "/stargate/get/config") {
      button.hidden = data.audio_spoken_messages_enabled?.value !== true;
    } else if (pathname === "/stargate/update/config" && data.success &&
               typeof data.results?.audio_spoken_messages_enabled === "boolean") {
      button.hidden = !data.results.audio_spoken_messages_enabled;
    }
  });
})();
