"use strict";

const get = id => document.getElementById(id);
let fingerprint = "";
let trusted = false;
let dryRunSetup = "";
let busy = false;
let polling = false;
let installation = null;
let discoveredGates = [];
let inspecting = false;
let hostProbe = 0;
const fields = [get("settings"), get("credentials"), get("options")];

async function api(action, data = {}) {
    const response = await fetch("api", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({action, ...data})
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Installer request failed.");
    return result;
}

function address() {
    return {address: get("address").value.trim(), port: Number(get("port").value)};
}

function settings() {
    const recovery = get("operation").value;
    if (recovery && !["install", "update"].includes(recovery)) {
        return {...address(), languages: "en", offline: false, recovery, deleteConversations: recovery === "uninstall" && !get("keep-conversations").checked, resetPairing: recovery === "uninstall" && get("reset-pairing").checked};
    }
    const languages = [...document.querySelectorAll("input[name=voice]:checked")]
        .map(box => box.value).sort().join(",");
    return {...address(), languages, offline: get("offline").checked, recovery, installRetro: installation?.retro === "absent" && get("install-retro").checked};
}

function resetRemovalOptions() {
    get("keep-conversations").checked = true;
    get("reset-pairing").checked = false;
    dryRunSetup = "";
}

function updateConfirmationSummary() {
    const target = address();
    const found = discoveredGates.find(gate => gate.address === target.address && gate.port === target.port);
    const name = installation?.name || found?.name;
    const endpoint = target.address + ":" + target.port;
    get("target-gate").textContent = name ? name + " · " + endpoint : endpoint;
    const uninstalling = get("operation").value === "uninstall";
    get("removal-summary").hidden = !uninstalling;
    const deleting = !get("keep-conversations").checked;
    const resetting = get("reset-pairing").checked;
    setText(get("conversation-summary"), deleting ? "Saved conversations will be deleted." : "Saved conversations will be kept.");
    setText(get("pairing-summary"), resetting ? "Portal pairing will be reset." : "Portal pairing will be kept.");
    get("conversation-summary").classList.toggle("destructive", deleting);
    get("pairing-summary").classList.toggle("destructive", resetting);
}

function updateRetroAddress() {
    const target = address();
    const planned = installation?.retro === "absent" &&
        ["install", "update"].includes(get("operation").value) && get("install-retro").checked;
    const available = installation?.retro === "present";
    get("retro-destination").hidden = !available && !planned;
    const url = available || planned ? "http://" + target.address + "/retro/dial.html" : "";
    if (get("retro-address").value !== url) setText(get("retro-copy-status"), "");
    get("retro-address").value = url;
    setText(get("retro-address-label"), planned ? "Retro address after installation" : "Retro address");
}

function updateInstallButton() {
    const mode = get("operation").value;
    get("voice-selection").hidden = !get("operation").options.length || (mode && !["install", "update"].includes(mode));
    get("removal-options").hidden = mode !== "uninstall";
    get("retro-options").hidden = !installation || !["install", "update"].includes(mode);
    setText(get("check"), "Preview operation");
    setText(get("install"), mode ? "Confirm " + mode : "Confirm operation");
    get("check").disabled = busy || inspecting || !installation || !get("operation").options.length;
    get("install").disabled = busy || inspecting || !installation || !get("operation").options.length || !trusted || dryRunSetup !== JSON.stringify(settings());
    updateConfirmationSummary();
    updateRetroAddress();
}

function redisplayAuthentication() {
    const mode = get("auth").value;
    get("key-options").hidden = mode !== "key";
    get("ssh-password-row").hidden = mode !== "password";
}

function clearPasswords() {
    ["key-passphrase", "ssh-password", "sudo-password"].forEach(id => get(id).value = "");
    get("sudo-options").open = false;
}

function resetHost() {
    hostProbe++;
    fingerprint = "";
    installation = null;
    setText(get("inspection-status"), "");
    trusted = false;
    resetRemovalOptions();
    get("confirm-host").hidden = true;
    get("credentials").hidden = true;
    get("options").hidden = true;
    setText(get("host-status"), "");
    if (get("key-path").dataset.selectedFile) get("key-path").value = "";
    delete get("key-path").dataset.selectedFile;
    setText(get("key-status"), "");
    get("key-file").value = "";
    get("trust").disabled = false;
    get("probe").disabled = false;
    clearPasswords();
    updateInstallButton();
}

function showTrusted() {
    trusted = true;
    get("confirm-host").hidden = true;
    get("credentials").hidden = false;
    get("options").hidden = true;
    setText(get("host-status"), "SSH host key verified. Choose how to sign in.");
    redisplayAuthentication();
    updateInstallButton();
}

async function authData() {
    const auth = get("auth").value;
    const keyFile = auth === "key" ? get("key-file").files[0] : null;
    return {
        auth,
        keyPath: auth === "key" && !keyFile ? get("key-path").value.trim() : "",
        keyData: keyFile ? await readKeyFile(keyFile) : null,
        keyPassphrase: auth === "key" ? get("key-passphrase").value : "",
        sshPassword: auth === "password" ? get("ssh-password").value : "",
        sudoPassword: get("sudo-password").value
    };
}

function showInstallation(result) {
    installation = result;
    dryRunSetup = "";
    const select = get("operation");
    select.replaceChildren();
    const add = (value, label) => select.add(localizedOption(label, value));
    const notes = {
        clean: "No managed installation detected. Install creates a recovery backup.",
        managed: "A managed installation is available. Preview the changes before confirming.",
        pending: "An interrupted operation needs recovery before other changes.",
        unmanaged: "An existing installation has no recovery baseline. Automatic changes require a recovery baseline. Contact the add-on maintainer before changing this installation."
    };
    if (result.state === "clean") add("install", "Install");
    if (result.state === "managed") {
        add("update", "Update");
        add("uninstall", "Uninstall");
        if (result.rollback) add("rollback", "Rollback to previous version");
    }
    if (result.state === "pending") add("recover", "Recover interrupted operation");
    setText(get("operation-note"), notes[result.state] || "Unknown installation state.");
    select.disabled = !select.options.length;
    get("install-retro-row").hidden = result.retro !== "absent";
    get("install-retro").checked = false;
    const retroNotes = {
        present: "Retro detected. The installer will check and integrate the Spoken Messages panel.",
        absent: "Retro was not detected. You can install the bundled, tested snapshot.",
        partial: "Incomplete Retro installation detected. It will be preserved."
    };
    setText(get("retro-status"), retroNotes[result.retro] || "");
    get("options").hidden = false;
    updateInstallButton();
}

async function inspectInstallation() {
    if (!trusted || busy || inspecting) return;
    const current = hostProbe;
    inspecting = true;
    installation = null;
    dryRunSetup = "";
    get("options").hidden = true;
    get("credentials").disabled = true;
    setText(get("inspection-status"), "Checking the installation on the Pi…");
    try {
        const result = await api("inspect", {...address(), ...await authData()});
        if (current !== hostProbe) return;
        showInstallation(result.installation);
        setText(get("inspection-status"), "Installation checked.");
    } catch (error) {
        if (current === hostProbe) setText(get("inspection-status"), error.message);
    } finally {
        inspecting = false;
        get("credentials").disabled = false;
        updateInstallButton();
    }
}

async function probe() {
    resetHost();
    const current = hostProbe;
    get("probe").disabled = true;
    setText(get("host-status"), "Reading SSH host key…");
    try {
        const response = await api("probe", address());
        if (current !== hostProbe) return;
        fingerprint = response.fingerprint;
        if (response.trusted) {
            showTrusted();
        } else {
            const keyType = response.keyType === "ssh-ed25519" ? "ed25519"
                : response.keyType.startsWith("ecdsa-") ? "ecdsa" : "rsa";
            get("fingerprint-command").textContent = `ssh-keygen -lf /etc/ssh/ssh_host_${keyType}_key.pub`;
            get("fingerprint").textContent = `${response.keyType} ${fingerprint}`;
            get("confirm-host").hidden = false;
            setText(get("host-status"), "");
        }
    } catch (error) {
        if (current === hostProbe) setText(get("host-status"), error.message);
    } finally {
        if (current === hostProbe) get("probe").disabled = false;
    }
}

async function trust() {
    const current = hostProbe;
    get("trust").disabled = true;
    try {
        await api("trust", {...address(), fingerprint});
        if (current === hostProbe) showTrusted();
    } catch (error) {
        if (current === hostProbe) setText(get("host-status"), error.message);
    } finally {
        if (current === hostProbe) get("trust").disabled = false;
    }
}

async function scan() {
    get("discover").disabled = true;
    setText(get("discovery-status"), "Looking for SG1 gates on the local network…");
    try {
        const {gates} = await api("discover");
        discoveredGates = gates;
        const list = get("gates");
        list.replaceChildren(localizedOption("Enter an address manually", ""));
        for (const gate of gates) list.add(new Option(`${gate.name} · ${gate.address}`, `${gate.address}:${gate.port}`));
        const active = address();
        list.value = gates.some(g => g.address === active.address && g.port === active.port)
            ? `${active.address}:${active.port}` : "";
        setText(get("discovery-status"), gates.length
            ? `Gates found: ${gates.length}`
            : "No gates found. You can enter the Pi address manually.");
        if (!active.address && gates.length === 1 && !busy) {
            list.value = `${gates[0].address}:${gates[0].port}`;
            pickGate();
        }
    } catch (error) {
        setText(get("discovery-status"), error.message);
    } finally {
        get("discover").disabled = false;
    }
}

function pickGate() {
    if (!get("gates").value) {
        get("address").focus();
        return;
    }
    const [host, port] = get("gates").value.split(":");
    get("address").value = host;
    get("port").value = port;
    void probe();
}

const previewLabels = [
    "Connecting over SSH", "SSH connection verified", "Installation bundle verified",
    "Existing installation checked", "Preparing voices and dependencies",
    "Dependencies ready", "Request validated", "Gate state checked",
    "Recovery plan prepared", "Preview verified"
];

const recoveryLabels = [
    "Preparing and checking the recovery plan", "Validated request", "Checked current state",
    "Prepared plan", "Saved recovery point", "Stopped services", "Applied files and dependencies",
    "Restored service settings", "Checked files and services", "Verified gate readiness"
];

// Vnitřní kruh měří průběh jediného aktivního kroku, nikoli celý proces.
const innerTicks = Array.from({length: 63}, (_, index) => {
    const mark = document.createElement("i");
    mark.style.setProperty("--tick-angle", (index * 360 / 63) + "deg");
    get("inner-dial").append(mark);
    return mark;
});

function render(report) {
    busy = report.state === "running";
    fields.forEach(field => field.disabled = busy);
    setText(get("quit"), busy ? "Quit installer…" : "Quit installer");
    const complete = report.state === "succeeded" && report.action === "install";
    get("ring").classList.toggle("complete", complete);
    document.querySelectorAll(".dial i").forEach((lamp, index) => {
        lamp.classList.toggle("lit", index < report.step);
        lamp.classList.toggle("active", busy && index === report.step);
    });
    const substep = busy && Number.isInteger(report.substep) ? report.substep : null;
    const visibleTicks = substep === null ? 0 : Math.floor(innerTicks.length * substep / 100);
    innerTicks.forEach((mark, index) => mark.classList.toggle("lit", index < visibleTicks));
    get("step-percentage").hidden = !busy;
    setText(get("step-percentage"), substep === null ? "Step: —" : "Step: " + substep + "%");
    get("percentage").textContent = (report.state === "succeeded" && report.step === 9 ? 100 : Math.min(99, Math.round(100 * report.step / 9))) + "%";
    get("state").classList.toggle("failed", report.state === "failed");
    if (busy) {
        setText(get("state"), report.phase || (report.action === "check" ? previewLabels : recoveryLabels)[report.step]);
    } else if (report.state === "succeeded") {
        setText(get("state"), complete ? "Operation verified" : (report.ready ? "Review the plan and confirm" : "No changes required"));
    } else if (report.state === "idle") {
        setText(get("state"), "Waiting for a gate");
    } else if (report.state === "failed") {
        setText(get("state"), "The job failed. See the report for details.");
    }
    const log = get("log");
    const following = log.scrollHeight - log.scrollTop - log.clientHeight < 24;
    log.textContent = (report.lines || []).join("\n");
    if (following) log.scrollTop = log.scrollHeight;
    updateInstallButton();
}

async function monitor(pendingSetup) {
    if (polling) return;
    polling = true;
    try {
        while (true) {
            const {report} = await api("status");
            render(report);
            if (report.state !== "running") {
                if (report.state === "succeeded" && report.action === "check" && report.ready && pendingSetup) {
                    dryRunSetup = pendingSetup;
                    updateInstallButton();
                }
                return report;
            }
            await new Promise(resolve => setTimeout(resolve, 750));
        }
    } catch (error) {
        setText(get("state"), error.message);
    } finally {
        polling = false;
    }
}

async function run(action) {
    const selected = settings();
    dryRunSetup = "";
    busy = true;
    fields.forEach(field => field.disabled = true);
    render({state: "running", action, step: 0, lines: [], recovery: selected.recovery});
    try {
        await api(action, {...selected, ...await authData()});
        const result = await monitor(action === "check" ? JSON.stringify(selected) : "");
        if (result && action === "install") {
            resetRemovalOptions();
            updateInstallButton();
        }
        if (result && (action === "install" || result.state === "failed")) await inspectInstallation();
    } catch (error) {
        setText(get("state"), error.message);
        get("state").classList.add("failed");
        busy = false;
        fields.forEach(field => field.disabled = false);
        get("quit").disabled = false;
        updateInstallButton();
    }
}

get("discover").addEventListener("click", scan);
get("gates").addEventListener("change", pickGate);
get("address").addEventListener("input", resetHost);
get("port").addEventListener("input", resetHost);
get("probe").addEventListener("click", probe);
get("trust").addEventListener("click", trust);
get("auth").addEventListener("change", redisplayAuthentication);
get("inspect").addEventListener("click", inspectInstallation);
get("credentials").addEventListener("input", () => {
    installation = null;
    dryRunSetup = "";
    get("options").hidden = true;
    setText(get("inspection-status"), "Check installation after changing credentials.");
    updateInstallButton();
});
function readKeyFile(file) {
    if (!file.size || file.size > 256 * 1024) throw new Error("Choose a private SSH key file under 256 KiB.");
    return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result.split(",", 2)[1]);
        reader.onerror = () => reject(new Error("Could not read the selected key file."));
        reader.readAsDataURL(file);
    });
}

get("key-file").addEventListener("change", () => {
    const file = get("key-file").files[0];
    const path = get("key-path");
    if (file && file.size && file.size <= 256 * 1024) {
        path.value = file.name;
        path.dataset.selectedFile = "true";
        setText(get("key-status"), "File selected. The installer will use this key.");
        return;
    }
    if (path.dataset.selectedFile) path.value = "";
    delete path.dataset.selectedFile;
    get("key-file").value = "";
    setText(get("key-status"), file ? "Choose a nonempty private key file up to 256 KiB." : "");
});
get("key-path").addEventListener("input", () => {
    get("key-file").value = "";
    delete get("key-path").dataset.selectedFile;
    setText(get("key-status"), "");
});
get("check").addEventListener("click", () => run("check"));
get("install").addEventListener("click", () => run("install"));
get("options").addEventListener("change", updateInstallButton);
get("copy-retro-address").addEventListener("click", async () => {
    const field = get("retro-address");
    try {
        await navigator.clipboard.writeText(field.value);
        setText(get("retro-copy-status"), "Address copied.");
    } catch {
        field.focus();
        field.select();
        setText(get("retro-copy-status"), "Copy the selected address.");
    }
});
get("quit").addEventListener("click", async () => {
    try {
        if (busy && !window.confirm(translate("An operation may still be running. Quit anyway?"))) return;
        clearPasswords();
        await api(busy ? "force-quit" : "quit");
        setText(get("state"), "Installer closed.");
        fields.forEach(field => field.disabled = true);
        get("quit").disabled = true;
    } catch (error) {
        setText(get("state"), error.message);
    }
});
initTranslations();
get("interface-language").addEventListener("change", event => changeLanguage(event.target.value));
void monitor();
void scan();

void api("last-report").then(({report}) => {
    if (report && report.lines && report.lines.length) {
        get("previous-log").textContent = report.lines.join("\n");
        get("last-report").hidden = false;
    }
}).catch(() => {});
