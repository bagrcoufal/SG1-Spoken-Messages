(() => {
  const config = document.getElementById("config");
  const home = document.getElementById("home-spoken-composer");
  if (!config && !home) return;

  const section = document.createElement("section");
  section.className = home ? "home-spoken-draft" : "card bg-light text-dark my-3";
  section.setAttribute("aria-labelledby", "local-spoken-title");
  section.innerHTML = `
    <div class="card-body">
      <h2 class="h5 card-title" id="local-spoken-title">Spoken Messages</h2>
      <a class="btn btn-outline-primary me-2" href="/spoken-mailbox.htm">Message inbox</a>
      <button class="btn btn-primary" type="button" aria-expanded="false"
        aria-controls="local-spoken-form">Send a message</button>
      <form class="mt-3" id="local-spoken-form" hidden>
        <div class="mb-3">
          <label class="form-label" for="local-spoken-recipient">Recipient</label>
          <select class="form-select" id="local-spoken-recipient" required></select>
        </div>
        <div class="mb-3">
          <label class="form-label" for="local-spoken-text">Message in Polish</label>
          ${home
            ? '<textarea class="form-control" id="local-spoken-text" rows="2" maxlength="300" required></textarea>'
            : '<input class="form-control" type="text" id="local-spoken-text" maxlength="300" required>'}
        </div>
        <div class="mb-3">
          <label class="form-label" for="local-spoken-language">${home ? "Language" : "Translation and playback language"}</label>
          <select class="form-select" id="local-spoken-language">
            <option value="en">English</option>
            <option value="cs">${home ? "Czech" : "Čeština"}</option>
          </select>
        </div>
        <div class="mb-3">
          <label class="form-label" for="local-spoken-translator">Translator</label>
          <select class="form-select" id="local-spoken-translator" aria-describedby="local-spoken-translator-help">
            <option value="gpt" selected>GPT (OpenAI via VPN)</option>
            <option value="local">A5 (local)</option>
          </select>
          <div class="form-text" id="local-spoken-translator-help">
            ${home ? "Preview uses OpenAI through the gate’s VPN."
              : "GPT sends the draft to OpenAI through the gate's VPN to create the preview."}
          </div>
        </div>
        <div class="mb-3">
          <p class="mb-1" data-translation-preview aria-live="polite" hidden>
            <strong>Translation preview:</strong> <span></span>
          </p>
          <p class="form-text mb-1" data-translation-status role="status"></p>
          <button class="btn btn-outline-primary btn-sm" type="button" data-retry-translation hidden>Retry translation</button>
        </div>
        <button class="btn btn-primary" type="submit" disabled>Send through Gate VPN</button>
        <button class="btn btn-outline-secondary" type="button" data-reload>Refresh recipients</button>
        <p class="mt-2 mb-0" role="status" aria-live="polite"></p>
      </form>
    </div>`;
  if (home) home.append(section);
  else config.before(section);

  const open = section.querySelector("[aria-controls]");
  const form = section.querySelector("form");
  const recipient = form.querySelector("#local-spoken-recipient");
  const message = form.querySelector("#local-spoken-text");
  const language = form.querySelector("#local-spoken-language");
  const provider = form.querySelector("#local-spoken-translator");
  const providerHelp = form.querySelector("#local-spoken-translator-help");
  const submit = form.querySelector("[type=submit]");
  const status = form.querySelector("p[role=status]:not([data-translation-status])");
  const translationStatus = form.querySelector("[data-translation-status]");
  const retryTranslation = form.querySelector("[data-retry-translation]");
  const preview = form.querySelector("[data-translation-preview]");
  const translated = preview.querySelector("span");
  let pending = false;
  let translation = null;
  let revision = 0;
  let timer = null;
  let translating = false;

  function draftText() {
    return message.value.replace(/[ \t]*[\r\n]+[ \t]*/g, " ").trim();
  }

  function currentTranslation() {
    return translation?.source === draftText() && translation.language === language.value
      && translation.provider === provider.value
      ? translation : null;
  }

  function updateSubmit() {
    submit.disabled = pending || !recipient.value || !currentTranslation();
    if (home) home.dataset.ready = String(!submit.disabled);
  }

  async function request(action, payload) {
    const response = await fetch("/spoken-send/api/" + action, {
      method: "POST",
      headers: {"Content-Type": "application/json", "X-SG1-VPN-Sender": "1"},
      body: JSON.stringify(payload),
      cache: "no-store",
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error);
    return result;
  }

  async function loadRecipients(sender = "") {
    if (pending) return;
    submit.disabled = true;
    const selected = recipient.value;
    recipient.replaceChildren(new Option("Choose a recipient", ""));
    status.textContent = "Loading recipients through the gate’s VPN…";
    try {
      const {recipients} = await request("recipients", {});
      for (const gate of recipients) {
        const option = new Option(gate.label, gate.id);
        option.disabled = gate.busy;
        recipient.add(option);
        if (gate.id === selected && !gate.busy) recipient.value = selected;
      }
      if (sender) {
        const matches = recipients.filter(gate => !gate.busy && gate.label.split(" · ")[0].trim() === sender);
        recipient.value = matches.length === 1 ? matches[0].id : "";
      }
      updateSubmit();
      status.textContent = recipients.some(gate => !gate.busy) ? "" : "No receiving gates are available.";
    } catch (error) {
      status.textContent = error.message || "Could not load recipients.";
    }
  }

  function toggleComposer(visible, sender) {
    form.hidden = !visible;
    open.setAttribute("aria-expanded", String(!form.hidden));
    if (visible) loadRecipients(sender);
  }

  open.addEventListener("click", () => toggleComposer(form.hidden));
  form.querySelector("[data-reload]").addEventListener("click", () => loadRecipients());
  recipient.addEventListener("change", updateSubmit);
  if (home) {
    home.addEventListener("spoken-compose", event => {
      toggleComposer(event.detail.visible, event.detail.sender);
      if (!form.hidden) message.focus();
    });
    home.addEventListener("spoken-send", () => {
      if (!form.hidden && !submit.disabled) form.requestSubmit();
    });
  }

  function scheduleTranslation() {
    revision++;
    translation = null;
    preview.hidden = true;
    translated.textContent = "";
    retryTranslation.hidden = true;
    updateSubmit();
    clearTimeout(timer);
    timer = null;
    const hasText = Boolean(draftText());
    translationStatus.textContent = hasText ? "Preparing translation…" : "";
    if (hasText) {
      timer = setTimeout(() => {
        timer = null;
        translateDraft();
      }, provider.value === "gpt" ? 1250 : 750);
    }
  }

  async function translateDraft() {
    const source = draftText();
    if (translating || pending || !source) return;
    const draftRevision = revision;
    const targetLanguage = language.value;
    const selectedProvider = provider.value;
    translating = true;
    translationStatus.textContent = selectedProvider === "gpt" ? "Translating with GPT…" : "Translating on A5…";
    try {
      const {text} = await request("translate", {text: source, language: targetLanguage, provider: selectedProvider});
      if (draftRevision === revision) {
        translation = {source, language: targetLanguage, provider: selectedProvider, text};
        translated.textContent = text;
        preview.hidden = false;
        translationStatus.textContent = "";
      }
    } catch (error) {
      if (draftRevision === revision) {
        translationStatus.textContent = error instanceof SyntaxError
          ? "The selected translator is unavailable."
          : error.message;
        retryTranslation.hidden = false;
      }
    } finally {
      translating = false;
      updateSubmit();
      if (draftRevision !== revision && timer === null) translateDraft();
    }
  }

  message.addEventListener("input", scheduleTranslation);
  language.addEventListener("change", scheduleTranslation);
  provider.addEventListener("change", () => {
    providerHelp.hidden = provider.value !== "gpt";
    scheduleTranslation();
  });
  retryTranslation.addEventListener("click", scheduleTranslation);

  async function follow(id, result) {
    status.textContent = result.status;
    for (let attempt = 0; !result.done && attempt < 50; attempt++) {
      await new Promise(resolve => setTimeout(resolve, 4000));
      result = await request("status", {id});
      status.textContent = result.status;
    }
  }

  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (home && !home.dataset.sendAllowed) return;
    const draft = currentTranslation();
    if (pending || !recipient.value || !draft) return;
    const id = Array.from(crypto.getRandomValues(new Uint8Array(16)), value =>
      value.toString(16).padStart(2, "0")).join("");
    pending = true;
    if (home) home.dataset.sending = "true";
    updateSubmit();
    message.readOnly = true;
    recipient.disabled = true;
    language.disabled = true;
    provider.disabled = true;
    status.textContent = "Submitting through the gate’s VPN…";
    try {
      const result = await request("send", {
        id, recipient: recipient.value, language: draft.language, text: draft.text,
      });
      await follow(id, result);
    } catch {
      try {
        await follow(id, await request("status", {id}));
      } catch {
        status.textContent = "The message result could not be verified. Check with the recipient before sending again.";
      }
    } finally {
      pending = false;
      if (home) delete home.dataset.sending;
      message.readOnly = false;
      recipient.disabled = false;
      language.disabled = false;
      provider.disabled = false;
      updateSubmit();
    }
  });
})();
