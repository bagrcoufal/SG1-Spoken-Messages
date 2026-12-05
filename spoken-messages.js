/* Launch the community sender from the original SG1 Configuration page. */
(() => {
  const form = document.getElementById("config");
  if (!form) return;

  const button = document.createElement("button");
  button.type = "button";
  button.textContent = "Send a message";
  button.className = "btn btn-primary";
  button.hidden = true;
  form.before(button);
  const status = document.createElement("p");
  status.setAttribute("role", "status");
  button.after(status);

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
      const response = await fetch("/stargate/do/spoken_messages_launch", {
        method: "POST",
        headers: {"X-SG1-Spoken-Launch": "1"},
        cache: "no-store",
      });
      if (!response.ok) throw new Error("Gate authorization unavailable");
      const {url, ticket} = await response.json();
      const target = new URL(url);
      if (target.protocol !== "https:" || target.username || target.password ||
          !/^[a-f0-9]{64}$/.test(ticket)) throw new Error("Invalid authorization");
      const handoff = tab.document.createElement("form");
      handoff.method = "post";
      handoff.action = target.href;
      for (const [name, value] of Object.entries({action: "gate_login", ticket})) {
        const input = tab.document.createElement("input");
        input.type = "hidden";
        input.name = name;
        input.value = value;
        handoff.append(input);
      }
      tab.document.body.append(handoff);
      tab.opener = null;
      handoff.submit();
    } catch {
      if (!tab.closed) tab.close();
      status.textContent = "This gate could not sign in. Check that the community bridge is running and that this address is configured as the local SG1 origin.";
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
