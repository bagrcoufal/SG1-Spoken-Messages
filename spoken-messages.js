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
  button.id = "spoken-send-message";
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
    status.textContent = czech ? "Přihlašování brány…" : "Signing in as this gate…";
    manual.hidden = true;
    button.disabled = true;
    manual.disabled = true;
    try {
      let response = await request("launch");
      if (response.status === 409) {
        const result = await response.json();
        if (result.error !== "pairing_required") throw new Error("Gate authorization unavailable");
        if (!useInvitation && Object.hasOwn(registration, result.enrollment)) {
          status.textContent = registration[result.enrollment][czech ? 0 : 1];
          manual.hidden = false;
          return;
        }
        const invite = window.prompt("Paste the one-time invitation for this gate.");
        if (!invite?.trim()) {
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
      const handoff = document.createElement("form");
      handoff.target = "_self";
      handoff.hidden = true;
      handoff.method = "post";
      handoff.action = target.href;
      for (const [name, value] of Object.entries({action: "gate_login", ticket, settings_origin: window.location.origin})) {
        const input = document.createElement("input");
        input.type = "hidden";
        input.name = name;
        input.value = value;
        handoff.append(input);
      }
      document.body.append(handoff);
      handoff.submit();
    } catch (error) {
      status.textContent = (error.message.startsWith("Pairing failed.") || error.message === registration.subspace_enrollment_pending[czech ? 0 : 1]) ? error.message : "This gate could not sign in. Check that the community bridge is running and that this address is configured as the local SG1 origin.";
    } finally {
      button.disabled = false;
      manual.disabled = false;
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

/* Give Spoken Messages its own section and save action. */
(() => {
  const form = document.getElementById("config");
  if (!form) return;
  const cs = navigator.language.toLowerCase().startsWith("cs");
  const tr = (en, cz) => cs ? cz : en;
  const card = document.createElement("section");
  card.className = "card mt-4 mb-4";
  card.id = "spoken-messages-settings";
  card.setAttribute("aria-labelledby", "spoken-settings-title");
  card.innerHTML = `
    <div class="card-body">
      <h2 class="h5" id="spoken-settings-title">${tr("Spoken Messages", "Mluvící brána")}</h2>
      <div data-spoken-links></div>
      <details id="home-image-panel" class="mt-3" hidden>
        <summary>${tr("Send an image", "Odeslat obrázek")}</summary>
        <div class="mt-2">
          <label class="form-label">${tr("Recipient", "Příjemce")}
            <select class="form-select" data-image-recipient></select>
          </label>
          <label class="form-label d-block">${tr("Choose an image", "Vyber obrázek")}
            <input class="form-control" type="file" accept="image/*" data-image-file>
          </label>
          <span data-image-filename hidden></span>
          <img data-image-preview alt="Prepared image" class="img-thumbnail my-2" style="max-height:12rem" hidden>
          <div>
            <button type="button" class="btn btn-primary" data-image-send disabled>${tr("Send image", "Odeslat obrázek")}</button>
            <button type="button" class="btn btn-outline-secondary" data-image-refresh>${tr("Refresh gates", "Obnovit brány")}</button>
          </div>
          <p role="status" class="my-2" data-image-report></p>
        </div>
      </details>
      <div data-spoken-fields class="mt-3"></div>
      <fieldset data-spoken-languages class="mt-3" hidden>
        <legend class="h6">${tr("Incoming message languages", "Jazyky příchozích zpráv")}</legend>
        <div data-spoken-language-fields></div>
      </fieldset>
      <div class="form-check mt-3">
        <input id="spoken-history-enabled" type="checkbox" class="form-check-input" disabled>
        <label for="spoken-history-enabled" class="form-check-label">${tr("Keep local conversation history", "Ukládat místní historii konverzací")}</label>
      </div>
      <p class="form-text">${tr("Stores sent messages and keeps incoming messages after playback. Turning it off hides existing history and stops adding to it.",
        "Ukládá odeslané zprávy a ponechá přijaté po přehrání. Vypnutí historii skryje a zastaví další ukládání.")}</p>
      <button type="button" class="btn btn-primary" data-save-spoken disabled>${tr("Save Spoken Messages settings", "Uložit nastavení mluvící brány")}</button>
      <span class="ms-2" role="status"></span>
    </div>`;
  form.before(card);
  const fields = card.querySelector("[data-spoken-fields]");
  const languageGroup = card.querySelector("[data-spoken-languages]");
  const languageFields = card.querySelector("[data-spoken-language-fields]");
  const links = card.querySelector("[data-spoken-links]");
  const imageForm = card.querySelector("#home-image-panel");
  const history = card.querySelector("#spoken-history-enabled");
  const save = card.querySelector("[data-save-spoken]");
  const status = card.querySelector("[role=status]");
  for (const control of form.parentElement.querySelectorAll('a[href="/spoken-mailbox.htm"], #spoken-message-launch, #spoken-send-message')) {
    if (!card.contains(control)) links.append(control);
  }

  const labels = {
    enabled: tr("Enable Spoken Messages", "Zapnout mluvící bránu"),
    dhd_all: tr("DHD indicator includes heard messages", "Kontrolka DHD zahrnuje i přehrané zprávy"),
    url: tr("Message portal URL", "Adresa portálu zpráv"),
    czech: tr("Czech", "Čeština"), english: tr("English", "Angličtina"),
    slovak: tr("Slovak", "Slovenština"), german: tr("German", "Němčina"),
    french: tr("French", "Francouzština"), polish: tr("Polish", "Polština"),
    dutch: tr("Dutch", "Nizozemština"), swedish: tr("Swedish", "Švédština"),
  };
  const mainFields = ["enabled", "dhd_all", "url"];
  const prefix = "audio_spoken_messages_";

  function removeStockMessageFields() {
    for (const label of form.querySelectorAll('#records_table label[for^="audio_spoken_messages_"]')) {
      if (label.parentElement.querySelector("[name]")?.name === label.htmlFor) label.parentElement.remove();
    }
  }

  function addField(name, item, container) {
    const key = name.slice(prefix.length);
    const row = document.createElement("div");
    const label = document.createElement("label");
    const input = document.createElement("input");
    const boolean = item.type === "bool";
    row.className = boolean ? "form-check mb-2" : "mb-3";
    label.className = boolean ? "form-check-label" : "form-label";
    label.htmlFor = name;
    label.textContent = labels[key] || item.desc;
    if (item.voice?.engine) {
      label.textContent += " — " + item.voice.engine +
        (item.voice.model ? " · " + item.voice.model : "");
    }
    input.id = input.name = name;
    input.type = boolean ? "checkbox" : "text";
    input.className = boolean ? "form-check-input" : "form-control";
    input.disabled = Boolean(item.protected);
    if (boolean) {
      input.checked = item.value === true;
      row.append(input, label);
    } else {
      input.value = item.value || "";
      row.append(label, input);
    }
    container.append(row);
  }

  window.jQuery(document).on("ajaxComplete", (_event, _xhr, request) => {
    if (new URL(request.url, window.location.href).pathname === "/stargate/get/config") {
      if (fields.children.length) removeStockMessageFields();
    }
  });
  const configReady = fetch("/stargate/get/config", {cache: "no-store"}).then(response => {
    if (!response.ok) throw new Error();
    return response.json();
  }).then(config => {
    for (const key of mainFields) {
      const name = prefix + key;
      if (config[name]) addField(name, config[name], fields);
    }
    for (const [name, item] of Object.entries(config)) {
      if (name.startsWith(prefix) && !mainFields.includes(name.slice(prefix.length))) {
        addField(name, item, languageFields);
      }
    }
    languageGroup.hidden = !languageFields.children.length;
    const launch = links.querySelector("#spoken-send-message");
    if (launch) launch.hidden = config[prefix + "enabled"]?.value !== true;
    imageForm.hidden = config[prefix + "enabled"]?.value !== true;
    removeStockMessageFields();
  }).catch(() => {
    status.textContent = tr("Could not load Spoken Messages settings.", "Nastavení mluvící brány se nepodařilo načíst.");
  });

  async function historyRequest(action) {
    const response = await fetch("/stargate/do/spoken_messages_mailbox", {
      method: "POST",
      headers: {"Content-Type": "application/json", "X-SG1-Spoken-Mailbox": "1"},
      body: JSON.stringify({action}),
      cache: "no-store",
    });
    if (!response.ok) throw new Error();
    return response.json();
  }

  const historyReady = historyRequest("history_settings").then(result => {
    history.checked = result.history_enabled === true;
    history.disabled = false;
  }).catch(() => {
    status.textContent = tr("History setting is unavailable.", "Nastavení historie není dostupné.");
  });
  Promise.all([configReady, historyReady]).then(() => { save.disabled = false; });

  save.addEventListener("click", async () => {
    save.disabled = true;
    try {
      const settings = Object.fromEntries([...card.querySelectorAll('[name^="audio_spoken_messages_"]:enabled')]
        .map(control => [control.name, control.type === "checkbox" ? String(control.checked) : control.value]));
      if (Object.keys(settings).length) {
        const result = await window.jQuery.ajax({
          type: "POST",
          url: "/stargate/update/config",
          dataType: "json",
          contentType: "application/json",
          data: JSON.stringify(settings),
        });
        if (!result.success) throw new Error(result.message || "");
        const launch = links.querySelector("#spoken-send-message");
        if (launch && Object.hasOwn(result.results || {}, prefix + "enabled")) {
          launch.hidden = result.results[prefix + "enabled"] !== true;
          imageForm.hidden = launch.hidden;
        }
      }
      if (!history.disabled) await historyRequest(history.checked ? "history_enable" : "history_disable");
      status.textContent = tr("Settings saved.", "Nastavení uloženo.");
    } catch (error) {
      status.textContent = error.message || tr("Could not save Spoken Messages settings.", "Nastavení mluvící brány se nepodařilo uložit.");
    } finally {
      save.disabled = false;
    }
  });
})();
