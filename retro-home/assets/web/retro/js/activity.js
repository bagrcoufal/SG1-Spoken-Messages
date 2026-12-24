const byId = id => document.getElementById(id);
const types = {call: "Call", message: "Message", image: "Image"};
const results = {
  established: "Connected", failed: "Failed", accepted: "Accepted", received: "Received",
  queued: "Queued", ready: "Ready", sending: "Sending", expired: "Expired", unconfirmed: "Unconfirmed"
};
const mailboxURL = "/stargate/do/spoken_messages_mailbox";
const launchURL = "/stargate/do/spoken_messages_launch";
const addressKey = address => Array.isArray(address) ? address.join("-") : "";
const dateFormat = new Intl.DateTimeFormat(undefined, {dateStyle: "medium", timeStyle: "short"});
let events = [];
let notices = [];

async function json(url, options = {}) {
  const response = await fetch(url, {cache: "no-store", signal: AbortSignal.timeout(10000), ...options});
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

function mailbox(action) {
  return json(mailboxURL, {
    method: "POST",
    headers: {"Content-Type": "application/json", "X-SG1-Spoken-Mailbox": "1"},
    body: JSON.stringify({action})
  });
}

async function sentMessages() {
  const messages = [];
  let before;
  do {
    const page = await json(launchURL, {
      method: "POST",
      headers: {"Content-Type": "application/json", "X-SG1-Spoken-Launch": "1", "X-SG1-Spoken-Composer": "1"},
      body: JSON.stringify({action: "sent", before})
    });
    messages.push(...page.messages);
    if (!page.next || (before && page.next >= before)) break;
    before = page.next;
  } while (true);
  return messages;
}

function callRow(call, book) {
  // SG1 uses inbound loopback to animate an incoming message or image.
  if (call.activity === "Inbound" && ["127.0.0.1", "::1"].includes(call.source_ip)) return null;
  if (call.kind === "message" || call.kind === "image") return null;
  const direction = call.activity === "Inbound" ? "incoming" : "outgoing";
  const address = addressKey(call.gate_address);
  const addressWithoutOrigin = call.gate_address?.length > 6
    ? addressKey(call.gate_address.slice(0, -1)) : "";
  const gate = book.find(g => address && addressKey(g.gate_address) === address)
    || book.find(g => addressWithoutOrigin && addressKey(g.gate_address) === addressWithoutOrigin)
    || book.find(g => call.source_ip && g.ip_address === call.source_ip);
  const name = call.gate_name && !["Unknown", "Unknown Address"].includes(call.gate_name)
    ? call.gate_name : gate?.name || "Unknown gate";
  return {time: call.start_time, type: "call", direction, name,
    address: address || addressKey(gate?.gate_address) || call.source_ip || "",
    result: call.activity === "Failed" ? "failed" : String(call.status || "established").toLowerCase()};
}

function messageRow(row, outgoing) {
  const direction = outgoing ? "outgoing" : "incoming";
  return {time: outgoing ? row.sent_at : row.received_at,
    type: row.kind === "image" ? "image" : "message", direction,
    name: (outgoing ? row.label : row.sender) || row.peer_id || "Unknown gate",
    address: row.peer_id || "", result: outgoing ? row.state : "received",
    size: row.size,
    conversation: row.peer_id ? "gate:" + row.peer_id : (outgoing ? "out:" : "in:") + row.id};
}

function render() {
  const type = byId("type").value;
  const direction = byId("direction").value;
  const search = byId("search").value.trim().toLowerCase();
  const addressSearch = /^\d+(?:[\s.,·-]+\d+)*$/.test(search) ? search.replace(/[\s.,·-]+/g, "-") : "";
  const matches = events.filter(event =>
    (!type || event.type === type) && (!direction || event.direction === direction)
    && (!search || `${event.name} ${event.address}`.toLowerCase().includes(search)
        || (addressSearch && event.address.includes(addressSearch))));
  const stamp = event => Date.parse(event.time || "") || 0;
  const order = byId("order").value === "oldest" ? 1 : -1;
  matches.sort((a, b) => order * (stamp(a) - stamp(b)));
  const rows = document.createDocumentFragment();
  for (const event of matches) {
    const row = document.createElement("tr");
    row.insertCell().textContent = stamp(event) ? dateFormat.format(new Date(event.time)) : "—";
    const category = row.insertCell();
    category.className = event.direction;
    category.textContent = `${event.direction === "incoming" ? "Incoming" : "Outgoing"} ${types[event.type].toLowerCase()}`;
    const gate = row.insertCell();
    gate.textContent = event.name;
    if (event.address && event.type === "call") {
      const address = document.createElement("small");
      address.textContent = event.address;
      gate.append(address);
    }
    const result = row.insertCell();
    result.textContent = results[event.result] || event.result || "—";
    if (["established", "accepted", "received"].includes(event.result)) result.className = "success";
    if (["failed", "expired"].includes(event.result)) result.className = "failure";
    if (event.type === "image" && event.size) {
      const size = document.createElement("small");
      size.textContent = `${Math.ceil(event.size / 1024)} KiB`;
      result.append(size);
    }
    const action = row.insertCell();
    if (event.conversation) {
      const link = document.createElement("a");
      link.href = "/spoken-mailbox.htm?" + new URLSearchParams({conversation: event.conversation});
      link.textContent = "Open chat";
      action.append(link);
    }
    rows.append(row);
  }
  byId("events").replaceChildren(rows);
  byId("status").textContent = [
    matches.length ? `${matches.length} of ${events.length} events` : "No matching events.",
    ...notices
  ].join(" · ");
}

async function load() {
  byId("refresh").disabled = true;
  byId("status").textContent = "Loading history…";
  try {
    const [calls, inbox, book] = await Promise.allSettled([
      mailbox("call_history").catch(() => json("/stargate/get/dialing_history")),
      mailbox("home_list"),
      json("/stargate/get/address_book?type=all")
    ]);
    const gates = Object.values(book.value?.address_book || {});
    events = (calls.value?.history || []).map(call => callRow(call, gates)).filter(Boolean);
    notices = calls.status === "rejected" ? ["Call history is unavailable."] : [];
    if (inbox.status === "rejected") notices.push("Message history is unavailable.");
    else if (!inbox.value.history_enabled) notices.push("Message and image history is disabled.");
    else {
      events.push(...inbox.value.messages.map(row => messageRow(row, false)));
      try {
        events.push(...(await sentMessages()).map(row => messageRow(row, true)));
      } catch {
        notices.push("Sent history is unavailable.");
      }
    }
    byId("totals").textContent = Object.entries(types).map(([key, label]) => {
      const count = events.filter(event => event.type === key).length;
      return `${count} ${label.toLowerCase()}${count === 1 ? "" : "s"}`;
    }).join(" · ");
    render();
  } finally {
    byId("refresh").disabled = false;
  }
}

for (const id of ["type", "direction", "order", "search"]) byId(id).addEventListener("input", render);
byId("refresh").addEventListener("click", load);
window.addEventListener("pageshow", event => { if (event.persisted && !byId("refresh").disabled) load(); });
load();
