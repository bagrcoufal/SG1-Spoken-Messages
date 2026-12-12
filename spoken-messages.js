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

  const registration = {
    subspace_enrollment_pending: ["Probíhá automatická registrace. Zkus to za chvíli.", "Automatic registration is in progress. Try again shortly."],
    subspace_verifier_unavailable: ["Ověřovací server v Subspace neodpovídá. Brána pokus automaticky zopakuje.", "The Subspace verification server is unreachable. The gate will retry automatically."],
    subspace_registry_unavailable: ["Oficiální seznam FAN bran je nedostupný. Brána pokus zopakuje.", "The official FAN registry is unavailable. The gate will retry."],
    subspace_gate_unverified: ["Tuto bránu se nepodařilo najít v oficiálním seznamu FAN bran.", "This gate could not be verified against the official FAN registry."],
    subspace_gate_already_registered: ["Tato brána už je registrovaná. Použij původní přihlašovací údaje nebo kontaktuj správce.", "This gate is already registered. Restore its original credentials or contact the administrator."],
    community_enrollment_unavailable: ["Hosting teď nemůže dokončit registraci. Brána pokus zopakuje.", "The hosting service could not complete registration. The gate will retry."],
  };
  const manual = document.createElement("button");
  manual.type = "button";
  manual.hidden = true;
  manual.className = "btn btn-outline-secondary";
  manual.textContent = czech ? "Použít pozvánku" : "Use an invitation";
  status.after(manual);

  async function sendMessage(useInvitation) {
    const tab = window.open("about:blank", "_blank");
    if (!tab) {
      status.textContent = "Allow pop-ups for this page to open the message sender.";
      return;
    }
    status.textContent = "";
    manual.hidden = true;
    tab.document.title = "Send a message";
    tab.document.body.textContent = "Signing in as this gate…";
    try {
      let response = await request("launch");
      if (response.status === 409) {
        const result = await response.json();
        if (result.error !== "pairing_required") throw new Error("Gate authorization unavailable");
        if (!useInvitation && Object.hasOwn(registration, result.enrollment)) {
          status.textContent = registration[result.enrollment][czech ? 0 : 1];
          manual.hidden = false;
          tab.close();
          return;
        }
        const invite = window.prompt("Paste the one-time invitation for this gate.");
        if (!invite?.trim()) {
          tab.close();
          return;
        }
        const paired = await request("pair", {invite: invite.trim()});
        if (!paired.ok) {
          manual.hidden = false;
          if (paired.status === 409) throw new Error(registration.subspace_enrollment_pending[czech ? 0 : 1]);
          throw new Error("Pairing failed. Check your invitation and the gate's registered address.");
        }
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
      status.textContent = (error.message.startsWith("Pairing failed.") || error.message === registration.subspace_enrollment_pending[czech ? 0 : 1]) ? error.message : "This gate could not sign in. Check that the community bridge is running and that this address is configured as the local SG1 origin.";
    }
  }
  button.addEventListener("click", () => sendMessage(false));
  manual.addEventListener("click", () => sendMessage(true));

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
