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
      <div role="status" class="small mb-2">
        <div>${tr("Receiver", "Přijímač")}: <span data-spoken-receiver>…</span></div>
        <div>${tr("Registration", "Registrace")}: <span data-spoken-registration>…</span></div>
      </div>
      <div data-spoken-links></div>
      <details id="stock-spoken-composer" class="mt-3" hidden>
        <summary>${tr("Send a message", "Odeslat zprávu")}</summary>
        <form class="mt-2">
          <label class="form-label">${tr("Recipient", "Příjemce")}
            <select class="form-select" name="recipient" required></select></label>
          <label class="form-label d-block">${tr("Message", "Zpráva")}
            <textarea class="form-control" name="message" rows="3" maxlength="300" required></textarea></label>
          <label class="form-label">${tr("Playback language", "Jazyk přehrání")}
            <select class="form-select" name="language" required></select></label>
          <label class="form-label">${tr("Translator", "Překladač")}
            <select class="form-select" name="translator"></select></label>
          <label class="form-label" data-source-language hidden>${tr("Message language", "Jazyk textu")}
            <select class="form-select" name="source_language"></select></label>
          <p class="form-text" data-translation-note hidden></p>
          <button type="submit" class="btn btn-primary" data-text-send disabled>${tr("Send message", "Odeslat zprávu")}</button>
          <button type="button" class="btn btn-outline-secondary" data-text-refresh>${tr("Refresh gates", "Obnovit brány")}</button>
          <button type="button" class="btn btn-outline-secondary" data-text-invite hidden>${tr("Use an invitation", "Použít pozvánku")}</button>
          <p role="status" class="my-2"></p>
        </form>
      </details>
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
      <span class="ms-2" role="status" data-spoken-save-status></span>
    </div>`;
  form.before(card);
  const fields = card.querySelector("[data-spoken-fields]");
  const languageGroup = card.querySelector("[data-spoken-languages]");
  const languageFields = card.querySelector("[data-spoken-language-fields]");
  const links = card.querySelector("[data-spoken-links]");
  const imageForm = card.querySelector("#home-image-panel");
  const textForm = card.querySelector("#stock-spoken-composer");
  const history = card.querySelector("#spoken-history-enabled");
  const save = card.querySelector("[data-save-spoken]");
  const status = card.querySelector("[data-spoken-save-status]");
  const receiverStatus = card.querySelector("[data-spoken-receiver]");
  const registrationStatus = card.querySelector("[data-spoken-registration]");
  const registrationLabels = {
    paired: tr("Registered", "Zaregistrováno"),
    pairing_required: tr("Invitation needed", "Je potřeba pozvánka"),
    subspace_enrollment_pending: tr("Waiting for verification", "Čeká na ověření"),
    relay_enrollment_pending: tr("Request sent. Waiting for verification.", "Žádost odeslána. Čeká na ověření."),
    subspace_verifier_unavailable: tr("Subspace verifier unavailable", "Ověřovač Subspace je nedostupný"),
    subspace_gate_unverified: tr("Gate could not be verified", "Bránu se nepodařilo ověřit"),
    subspace_registry_unavailable: tr("Subspace catalog unavailable", "Katalog Subspace je nedostupný"),
    subspace_gate_already_registered: tr("Gate address already registered", "Adresa brány už je registrovaná"),
    community_enrollment_unavailable: tr("Relay registration unavailable", "Registrace na portálu je nedostupná"),
  };

  async function refreshRegistration() {
    try {
      const response = await fetch("/stargate/do/spoken_messages_launch", {
        method: "POST",
        headers: {"Content-Type": "application/json", "X-SG1-Spoken-Launch": "1", "X-SG1-Spoken-Composer": "1"},
        body: JSON.stringify({action: "registration"}),
        cache: "no-store",
        signal: AbortSignal.timeout(4000),
      });
      if (!response.ok) throw new Error();
      const result = await response.json();
      if (result.receiver !== "running") throw new Error();
      receiverStatus.textContent = tr("Running", "Běží");
      registrationStatus.textContent = registrationLabels[result.registration] || tr("Unknown", "Neznámá");
    } catch (_) {
      receiverStatus.textContent = tr("Unavailable", "Nedostupný");
      registrationStatus.textContent = tr("Unknown", "Neznámá");
    }
  }
  refreshRegistration();
  setInterval(() => { if (!document.hidden) refreshRegistration(); }, 15000);
  window.addEventListener("sg1-spoken-paired", refreshRegistration);
  for (const control of form.parentElement.querySelectorAll('a[href="/spoken-mailbox.htm"], #spoken-message-launch')) {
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
    textForm.hidden = imageForm.hidden = config[prefix + "enabled"]?.value !== true;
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
        if (Object.hasOwn(result.results || {}, prefix + "enabled")) {
          textForm.hidden = imageForm.hidden = result.results[prefix + "enabled"] !== true;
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
