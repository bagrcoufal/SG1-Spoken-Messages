const byId = id => document.getElementById(id);
const standalone = Boolean(byId("sg1-standalone-history"));
const view = byId("view");
const nativeStatus = byId("status-line");
const nativeTable = byId("rows")?.closest(".history-scroll");
const canIntegrate = view && nativeStatus && nativeTable
  && [...view.options].some(option => option.value === "history")
  && ["direction", "order", "search", "refresh"].every(id => byId(id));

if (!standalone && canIntegrate) installIntoHistory();

function installIntoHistory() {
  const options = [["All events", "sg1-all"], ["Text messages", "sg1-message"], ["Images", "sg1-image"]];
  for (const [label, value] of options) view.add(new Option(label, value));
  const style = document.createElement("link");
  style.rel = "stylesheet";
  style.href = new URL("../css/activity.css?v=3", import.meta.url);
  document.head.append(style);
  const summary = document.createElement("span");
  summary.id = "sg1-activity-totals";
  summary.hidden = true;
  nativeStatus.before(summary);
  const status = document.createElement("p");
  status.id = "sg1-activity-status";
  status.className = "status-line";
  status.setAttribute("role", "status");
  status.hidden = true;
  nativeStatus.after(status);
  const container = document.createElement("div");
  container.id = "sg1-activity-table";
  container.className = "history-scroll";
  container.tabIndex = 0;
  container.hidden = true;
  const table = document.createElement("table");
  const heading = table.createTHead().insertRow();
  for (const label of ["Time", "Event", "Gate", "Address / Source", "Result", "Conversation"]) {
    const cell = document.createElement("th");
    cell.scope = "col";
    cell.textContent = label;
    heading.append(cell);
  }
  table.createTBody().id = "sg1-activity-rows";
  container.append(table);
  nativeTable.after(container);
}
const types = {call: "Call", message: "Message", image: "Image"};
const results = {
  established: "Connected", failed: "Failed", accepted: "Accepted", received: "Received",
  queued: "Queued", ready: "Ready", sending: "Sending", expired: "Expired", unconfirmed: "Unconfirmed"
};
const mailboxURL = "/stargate/do/spoken_messages_mailbox";
const launchURL = "/stargate/do/spoken_messages_launch";
const addressKey = address => Array.isArray(address) ? address.join("-") : "";
const dateFormat = new Intl.DateTimeFormat(undefined, {dateStyle: "medium", timeStyle: "short"});
const mode = () => byId("view")?.value;
const active = () => standalone || mode()?.startsWith("sg1-");
const statusLine = byId(standalone ? "status" : "sg1-activity-status");
const totals = byId(standalone ? "totals" : "sg1-activity-totals");
let events = [];
let loading = false;
let loaded = false;
let legacyDirection = [];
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

const calls = () => mailbox("call_history").catch(() => json("/stargate/get/dialing_history"));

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
  if (!active()) return;
  const type = standalone ? byId("type").value : mode() === "sg1-all" ? "" : mode().slice(4);
  const direction = byId("direction").value;
  const search = byId("search").value.trim().toLowerCase();
  const addressSearch = /^\d+(?:[\s.,·-]+\d+)*$/.test(search) ? search.replace(/[\s.,·-]+/g, "-") : "";
  const matches = events.filter(event =>
    (!type || event.type === type) && (!direction || direction === "all" || event.direction === direction)
    && (!search || `${event.name} ${event.address}`.toLowerCase().includes(search)
        || (addressSearch && event.address.includes(addressSearch))));
  const stamp = event => Date.parse(event.time || "") || 0;
  const order = ["oldest", "asc"].includes(byId("order").value) ? 1 : -1;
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
    if (standalone && event.address && event.type === "call") {
      const address = document.createElement("small");
      address.textContent = event.address;
      gate.append(address);
    }
    if (!standalone) row.insertCell().textContent = event.address || "—";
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
      link.className = "sg1-open-chat";
      action.append(link);
    }
    rows.append(row);
  }
  byId(standalone ? "events" : "sg1-activity-rows").replaceChildren(rows);
  statusLine.textContent = [
    matches.length ? `${matches.length} of ${events.length} events` : "No matching events.",
    ...notices
  ].join(" · ");
}

async function load() {
  if (loading) return;
  loading = true;
  byId("refresh").disabled = true;
  statusLine.textContent = "Loading history…";
  try {
    const [callData, inbox, book] = await Promise.allSettled([
      calls(),
      mailbox("home_list"),
      json("/stargate/get/address_book?type=all")
    ]);
    const gates = Object.values(book.value?.address_book || {});
    events = (callData.value?.history || []).map(call => callRow(call, gates)).filter(Boolean);
    notices = callData.status === "rejected" ? ["Call history is unavailable."] : [];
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
    totals.textContent = Object.entries(types).map(([key, label]) => {
      const count = events.filter(event => event.type === key).length;
      return `${count} ${label.toLowerCase()}${count === 1 ? "" : "s"}`;
    }).join(" · ");
    loaded = true;
    render();
  } catch {
    if (active()) statusLine.textContent = "Unable to load connection history.";
  } finally {
    loading = false;
    byId("refresh").disabled = false;
  }
}

if (standalone) {
  for (const id of ["type", "direction", "order", "search"]) byId(id).addEventListener("input", render);
  byId("refresh").addEventListener("click", load);
  load();
} else if (canIntegrate) {
  const table = byId("sg1-activity-table");
  const direction = byId("direction");
  const order = byId("order");
  const show = () => {
    const viewing = active();
    const previous = !table.hidden;
    table.hidden = statusLine.hidden = totals.hidden = !viewing;
    nativeTable.hidden = nativeStatus.hidden = viewing;
    if (viewing && !previous) {
      legacyDirection = [...direction.options].map(option => option.textContent);
      for (const option of direction.options) {
        option.textContent = {incoming:"Incoming",outgoing:"Outgoing",all:"Both directions"}[option.value]
          || option.textContent;
      }
    } else if (!viewing && previous) {
      [...direction.options].forEach((option, i) => { option.textContent = legacyDirection[i]; });
    }
    if (viewing) {
      direction.disabled = order.disabled = false;
      if (loaded) render();
      else load();
    }
  };
  document.addEventListener("change", event => {
    if ([view, direction, order].includes(event.target) && active()) {
      event.stopPropagation();
      show();
    } else if (event.target === view) {
      show();
    }
  }, true);
  document.addEventListener("input", event => {
    if (active() && event.target === byId("search")) {
      event.stopPropagation();
      if (loaded) render();
    }
  }, true);
  document.addEventListener("click", event => {
    if (active() && event.target === byId("refresh")) {
      event.stopPropagation();
      load();
    }
  }, true);
  new MutationObserver(() => {
    if (active()) {
      if (direction.disabled) direction.disabled = false;
      if (order.disabled) order.disabled = false;
    }
  }).observe(direction.closest(".filters") || direction, {subtree:true, attributes:true, attributeFilter:["disabled"]});
  show();
}
window.addEventListener("pageshow", event => { if (event.persisted && active()) load(); });
