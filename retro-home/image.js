(() => {
  const panel = document.getElementById("home-image-panel");
  if (!panel) return;
  const pick = panel.querySelector("[data-image-file]");
  const preview = panel.querySelector("[data-image-preview]");
  const filename = panel.querySelector("[data-image-filename]");
  const recipient = panel.querySelector("[data-image-recipient]");
  const refreshButton = panel.querySelector("[data-image-refresh]");
  const report = panel.querySelector("[data-image-report]");
  const sendButton = panel.querySelector("[data-image-send]");
  let compressed = null, activeURL = null, busy = false, loading = false;
  let generation = 0, attempt = null;
  let lastRefreshFailed = false;

  const errors = {
    recipient_unavailable: "The recipient is no longer available.",
    queue_full: "The recipient's queue is full.",
    image_relay_unavailable: "The image relay is unavailable.",
    sender_not_authorized: "This gate is not authorized to send.",
    image_history_full: "Image history is full. Delete saved images to free space.",
    image_history_unavailable: "Image history is unavailable. The image may not have been saved."
  };

  async function api(action, id) {
    const response = await fetch("/stargate/do/spoken_messages_launch", {
      method: "POST", headers: {"Content-Type": "application/json", "X-SG1-Image": action, "X-SG1-Spoken-Launch":"1", "X-SG1-Spoken-Composer":"1"},
      body: JSON.stringify({action, id}), cache: "no-store"
    });
    const data = await response.json();
    if (!response.ok) throw new Error(errors[data.error] || data.error || "The image relay is unavailable.");
    return data;
  }

  function display(blob) {
    if (activeURL) URL.revokeObjectURL(activeURL);
    activeURL = blob ? URL.createObjectURL(blob) : null;
    preview.hidden = !blob;
    if (blob) preview.src = activeURL;
    else preview.removeAttribute("src");
  }

  function ready() {
    return Boolean(compressed && recipient.value && !recipient.selectedOptions[0]?.disabled && !busy && !loading);
  }
  function update() {
    recipient.disabled = pick.disabled = busy || loading;
    refreshButton.disabled = busy || loading;
    if (sendButton) sendButton.disabled = !ready();
    document.dispatchEvent(new Event("sg1-image-state"));
  }

  async function refresh() {
    if (busy || loading) return;
    loading = true; update();
    const previous = recipient.value;
    try {
      const entries = (await api("recipients")).recipients;
      lastRefreshFailed = false;
      recipient.replaceChildren(new Option("Choose a gate", ""));
      for (const row of entries) {
        const option = new Option(row.label + (row.busy ? " · Busy" : ""), row.id);
        option.disabled = row.busy;
        recipient.add(option);
      }
      if (entries.some(row => row.id === previous && !row.busy)) recipient.value = previous;
      else if (entries.filter(row => !row.busy).length === 1) recipient.value = entries.find(row => !row.busy).id;
      if (!entries.some(row => !row.busy)) report.textContent = "No gate is currently accepting images.";
      else if (!compressed) report.textContent = "";
    } catch (error) {
      lastRefreshFailed = true;
      recipient.replaceChildren(new Option("Gates are unavailable", ""));
      report.textContent = error.message + " Check the network/VPN. Retrying automatically.";
    } finally { loading = false; update(); }
  }

  async function prepareOnGate(canvas) {
    const png = await new Promise(resolve => canvas.toBlob(resolve, "image/png"));
    if (!png || png.size > 1024 * 1024) throw new Error("Could not prepare the image.");
    const response = await fetch("/stargate/do/spoken_messages_launch", {
      method: "POST", headers: {"Content-Type": png.type, "X-SG1-Image":"prepare","X-SG1-Spoken-Launch":"1","X-SG1-Spoken-Composer":"1"},
      body: png
    });
    if (!response.ok) {
      const result = await response.json();
      throw new Error(result.error || "Image conversion on the gate failed.");
    }
    const result = await response.blob();
    if (result.type !== "image/webp" || result.size > 100 * 1024) {
      throw new Error("The gate did not return valid WebP.");
    }
    return result;
  }

  async function compress(file) {
    if (file.size > 20 * 1024 * 1024) throw new Error("Source file exceeds 20 MB.");
    const bitmap = await createImageBitmap(file);
    try {
      const canvas = document.createElement("canvas");
      for (let max = 480; max >= 160; max -= 80) {
        const scale = Math.min(1, max / Math.max(bitmap.width, bitmap.height));
        canvas.width = Math.max(1, Math.round(bitmap.width * scale));
        canvas.height = Math.max(1, Math.round(bitmap.height * scale));
        canvas.getContext("2d").drawImage(bitmap, 0, 0, canvas.width, canvas.height);
        for (const quality of [0.8, 0.65, 0.5, 0.35]) {
          const blob = await new Promise(resolve => canvas.toBlob(resolve, "image/webp", quality));
          if (!blob || blob.type !== "image/webp") return await prepareOnGate(canvas);
          if (blob.size <= 100 * 1024) return blob;
        }
      }
      throw new Error("Image cannot be reduced below 100 KiB.");
    } finally { bitmap.close(); }
  }

  pick.addEventListener("change", async () => {
    const current = ++generation;
    compressed = null; attempt = null; display(null); update();
    const file = pick.files[0];
    filename.textContent = file?.name || "No file selected";
    if (!file) return;
    report.textContent = "Preparing WebP…";
    try {
      const blob = await compress(file);
      if (current !== generation) return;
      compressed = blob; display(blob);
      report.textContent = Math.ceil(blob.size / 1024) + (sendButton ? " KiB" : " KiB · Press DHD to send.");
    } catch (error) {
      if (current === generation) report.textContent = error.message;
    }
    update();
  });

  async function sendImage() {
    if (!ready()) return;
    if (!attempt || attempt.recipient !== recipient.value || attempt.blob !== compressed) {
      const id = Array.from(crypto.getRandomValues(new Uint8Array(16)),
        byte => byte.toString(16).padStart(2, "0")).join("");
      attempt = {id, recipient: recipient.value, blob: compressed};
    }
    busy = true; update();
    report.textContent = "Sending image…";
    try {
      const response = await fetch("/stargate/do/spoken_messages_launch", {
        method: "POST",
        headers: {"Content-Type":"image/webp", "X-SG1-Image":"send","X-SG1-Spoken-Launch":"1","X-SG1-Spoken-Composer":"1",
                  "X-Image-Recipient":attempt.recipient, "X-Image-Id":attempt.id},
        body: attempt.blob
      });
      let result = await response.json();
      if (!response.ok) throw new Error(errors[result.error] || result.error || "Transfer failed.");
      let historyWarning = result.history_warning;
      for (let poll=0; poll<100 && !result.done; poll++) {
        report.textContent = result.status === "sending" ? "The recipient is processing the message…" : "Waiting for the recipient…";
        await new Promise(resolve => setTimeout(resolve,2000));
        result = await api("status",attempt.id);
        historyWarning ||= result.history_warning;
      }
      if (!result.done) throw new Error("Delivery is unconfirmed. Retry the same draft to check its status.");
      if (result.status !== "accepted") {
        attempt = null;
        throw new Error("Delivery failed: " + result.status);
      }
      compressed = null; attempt = null; pick.value = ""; filename.textContent = "No file selected"; display(null);
      report.textContent = "The gate received the image." + (historyWarning ? " " + errors[historyWarning] : "");
      if (!historyWarning) document.dispatchEvent(new Event("sg1-image-delivered"));
    } catch (error) { report.textContent = error.message; }
    finally { busy = false; update(); }
  }

  recipient.addEventListener("change", update);
  refreshButton.addEventListener("click", refresh);
  if (sendButton) {
    sendButton.addEventListener("click", sendImage);
    panel.addEventListener("toggle", () => { if (panel.open) refresh(); });
  }
  setInterval(() => {
    if (!document.hidden && !panel.hidden && (!sendButton || panel.open) && lastRefreshFailed) refresh();
  }, 5000);
  window.sg1SendImageReady = ready;
  window.sg1SendImage = sendImage;
  window.sg1RefreshImages = refresh;
  update();
})();
