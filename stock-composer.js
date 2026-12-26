/* Local SG1 Configuration composer; the gate talks to the relay server-side. */
(() => {
  const panel = document.getElementById("stock-spoken-composer");
  if (!panel) return;
  const form = panel.querySelector("form");
  const recipient = form.elements.recipient;
  const language = form.elements.language;
  const draft = form.elements.message;
  const translator = form.elements.translator;
  const source = form.elements.source_language;
  const sourceLabel = panel.querySelector("[data-source-language]");
  const note = panel.querySelector("[data-translation-note]");
  const report = panel.querySelector("[role=status]");
  const send = panel.querySelector("[data-text-send]");
  const refresh = panel.querySelector("[data-text-refresh]");
  const invite = panel.querySelector("[data-text-invite]");
  const cs = navigator.language.toLowerCase().startsWith("cs");
  const tr = (en, cz) => cs ? cz : en;
  const names = new Intl.DisplayNames([cs ? "cs" : "en"], {type: "language"});
  let gates = [], translators = {}, busy = false, loading = false, attempt = null;

  const errors = {
    pairing_required: tr("This gate needs pairing before sending.", "Bránu je třeba před odesláním spárovat."),
    recipient_unavailable: tr("The recipient is no longer available.", "Příjemce už není dostupný."),
    recipient_language_unsupported: tr("The recipient no longer accepts this language.", "Příjemce už nepřijímá tento jazyk."),
    translation_busy: tr("The translator is busy. Try again shortly.", "Překladač je zaneprázdněný. Zkus to za chvíli."),
    translation_too_long: tr("The translation exceeds 300 characters.", "Překlad přesahuje 300 znaků."),
    unsupported_translation_language: tr("This translation direction is unavailable.", "Tento směr překladu není dostupný."),
    translation_not_configured: tr("This translator is not configured.", "Tento překladač není nastavený."),
    translation_unavailable: tr("Translation failed. Your draft is still here.", "Překlad selhal. Text zůstal zachován."),
  };
  async function api(action, data = {}) {
    const response = await fetch("/stargate/do/spoken_messages_launch", {
      method: "POST", headers: {"Content-Type":"application/json", "X-SG1-Spoken-Launch":"1", "X-SG1-Spoken-Composer":"1"},
      body: JSON.stringify({action, ...data}), cache: "no-store", signal: AbortSignal.timeout(28000),
    });
    const result = await response.json();
    if (!response.ok) {
      const error = new Error(errors[result.error] || result.error || tr("The messaging service is unavailable.", "Služba zpráv není dostupná."));
      error.code = result.error;
      error.enrollment = result.enrollment;
      error.definitive = response.status < 500 && result.error !== "request_id_conflict";
      throw error;
    }
    return result;
  }
  function update() {
    const text = draft.value.trim().replace(/\s+/gu, " ");
    send.disabled = busy || loading || !recipient.value || !language.value || !text ||
      [...text].length > 300 || (translator.value === "opus" && !source.value);
    refresh.disabled = busy || loading;
  }
  function showTranslators() {
    const selected = translator.value;
    translator.replaceChildren(new Option(tr("Do not translate", "Nepřekládat"), "none"));
    if (translators.gpt?.includes(language.value)) translator.add(new Option("GPT (online)", "gpt"));
    const sources = [...new Set((translators.opus ?? [])
      .map(value => value === "en" ? ["cs", "en"] : value.split("-"))
      .filter(([, target]) => target === language.value)
      .map(([from]) => from))];
    const oldSource = source.value;
    source.replaceChildren(...sources.map(code => new Option(names.of(code), code)));
    if (sources.length > 1) source.prepend(new Option(tr("Choose the language you wrote in", "Vyber jazyk původního textu"), ""));
    if (sources.includes(oldSource)) source.value = oldSource;
    else if (sources.length > 1) source.value = "";
    if (sources.length) translator.add(new Option("OPUS-MT (offline)", "opus"));
    if ([...translator.options].some(option => option.value === selected)) translator.value = selected;
    showTranslation();
  }
  function showTranslation() {
    sourceLabel.hidden = translator.value !== "opus";
    source.required = translator.value === "opus";
    note.textContent = translator.value === "gpt"
      ? tr("Your text is sent to OpenAI for translation when you press Send.", "Při odeslání se text pošle OpenAI k překladu.") : "";
    note.hidden = !note.textContent;
    update();
  }
  function showLanguages() {
    const old = language.value;
    const gate = gates.find(item => item.id === recipient.value);
    const codes = gate?.languages ?? (gate ? ["en", "cs"] : []);
    language.replaceChildren(...codes.map(code => new Option(names.of(code), code)));
    if (codes.includes(old)) language.value = old;
    showTranslators();
  }
  async function load() {
    if (busy || loading) return;
    loading = true; update();
    const old = recipient.value;
    report.textContent = tr("Loading gates…", "Načítám brány…");
    try {
      const result = await api("recipients");
      gates = result.recipients;
      translators = result.translators ?? {};
      recipient.replaceChildren(new Option(tr("Choose a recipient", "Vyber příjemce"), ""));
      for (const gate of gates) {
        const option = new Option(gate.label + (gate.busy ? " · Busy" : ""), gate.id);
        option.disabled = gate.busy;
        recipient.add(option);
      }
      if (gates.some(gate => gate.id === old && !gate.busy)) recipient.value = old;
      else if (gates.filter(gate => !gate.busy).length === 1) recipient.value = gates.find(gate => !gate.busy).id;
      showLanguages();
      report.textContent = "";
      invite.hidden = true;
    } catch (error) {
      gates = []; translators = {};
      showLanguages();
      report.textContent = error.message;
      invite.hidden = error.code !== "pairing_required";
    } finally { loading = false; update(); }
  }
  async function pair() {
    const code = window.prompt(tr("Paste the one-time invitation for this gate.", "Vlož jednorázovou pozvánku pro tuto bránu."));
    if (!code?.trim()) return;
    invite.disabled = true;
    try {
      const response = await fetch("/stargate/do/spoken_messages_pair", {
        method:"POST", headers:{"Content-Type":"application/json", "X-SG1-Spoken-Launch":"1"},
        body: JSON.stringify({invite:code.trim()}), cache:"no-store",
      });
      if (!response.ok) throw new Error(tr("Pairing failed. Check the invitation and registered gate address.", "Párování selhalo. Zkontroluj pozvánku a registrovanou adresu brány."));
      window.dispatchEvent(new Event("sg1-spoken-paired"));
      await load();
    } catch (error) { report.textContent = error.message; }
    finally { invite.disabled = false; }
  }
  async function deliver() {
    if (send.disabled) return;
    const text = draft.value.trim().replace(/\s+/gu, " ");
    const entry = {recipient:recipient.value, language:language.value, text};
    const provider = translator.value;
    const inputLanguage = provider === "opus" ? source.value : undefined;
    const snapshot = JSON.stringify({...entry, provider, inputLanguage});
    busy = true; update();
    let submitted = false;
    try {
      if (attempt?.snapshot !== snapshot) {
        let outgoing = text;
        if (provider !== "none") {
          report.textContent = tr("Translating…", "Překládám…");
          outgoing = (await api("translate", {text, language:entry.language, provider, source_language:inputLanguage})).text;
          if (typeof outgoing !== "string" || !outgoing.trim() || [...outgoing].length > 300)
            throw new Error(tr("Translation is empty or too long. Your draft is still here.", "Překlad je prázdný nebo dlouhý. Text zůstal zachován."));
        }
        const id = Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2,"0")).join("");
        attempt = {snapshot, payload:{...entry, text:outgoing, id}};
      }
      const payload = attempt.payload;
      report.textContent = tr("Sending…", "Odesílám…");
      submitted = true;
      let result = await api("send", payload);
      for (let poll = 0; poll < 50 && !result.done; poll++) {
        report.textContent = tr("Delivery status: ", "Stav doručení: ") + result.status;
        await new Promise(resolve => setTimeout(resolve, 4000));
        result = await api("status", {id:payload.id});
      }
      if (!result.done) throw new Error(tr("Delivery is unconfirmed. Retry to check the same message.", "Doručení není potvrzené. Opakování zkontroluje stejnou zprávu."));
      report.textContent = tr("Delivery status: ", "Stav doručení: ") + result.status;
      attempt = null;
      if (result.status === "accepted") draft.value = "";
    } catch (error) {
      if (submitted && error.definitive) attempt = null;
      report.textContent = submitted && !error.definitive
        ? tr("Delivery is unconfirmed. Retry to check the same message.", "Doručení není potvrzené. Opakování zkontroluje stejnou zprávu.")
        : error.message;
      invite.hidden = error.code !== "pairing_required";
    } finally { busy = false; update(); }
  }
  panel.addEventListener("toggle", () => { if (panel.open) load(); });
  refresh.addEventListener("click", load);
  invite.addEventListener("click", pair);
  recipient.addEventListener("change", () => { showLanguages(); update(); });
  language.addEventListener("change", showTranslators);
  translator.addEventListener("change", showTranslation);
  source.addEventListener("change", update);
  draft.addEventListener("input", update);
  form.addEventListener("submit", event => {event.preventDefault(); deliver();});
  update();
})();
