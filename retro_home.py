"""Install the optional Spoken Messages panel on both SG1 Retro dial pages."""
import argparse
from pathlib import Path
import re

from install import write_file

ASSETS = Path(__file__).with_name("retro-home")
VERSION = "spoken-home-10-history"
CLOSE = "<!-- SG1 SPOKEN HOME END -->"
OPEN = "<!-- SG1 SPOKEN HOME BEGIN -->"


def insert(source, anchor, addition):
    if source.count(anchor) != 1:
        raise ValueError(f"Unsupported Retro layout near {anchor.strip()}")
    return source.replace(anchor, anchor + "\n" + addition, 1)


def changes(target, local_gateway=False):
    retro = target / "web/retro"
    dial = retro / "js/dial.js"
    logic = dial.read_text()
    hooks = (
        ("    gateStatus = await responseStatus.json();",
         "    document.dispatchEvent(new CustomEvent('retro-gate-status', {detail: gateStatus}));"),
        ("function handleOffline() {",
         "  document.dispatchEvent(new CustomEvent('retro-gate-status', {detail: null}));"),
    )
    for anchor, line in hooks:
        if line not in logic:
            logic = insert(logic, anchor, line)
    if "retro-centre-press" not in logic:
        anchor = "async function dhd_press(symbol, key) {"
        if logic.count(anchor) != 1:
            raise ValueError("Unsupported Retro center button handler")
        logic = logic.replace(anchor, """async function dhd_press(symbol, key, skipComposer = false) {
  if (`${symbol}` === '0' && key && !skipComposer) {
    const press = new CustomEvent('retro-centre-press', {
      cancelable: true, detail: {dial: () => dhd_press(symbol, key, true)}
    });
    if (!document.dispatchEvent(press)) return;
  }""", 1)
    result = {dial: (logic.encode(), dial)}
    panel = (ASSETS / "panel.html").read_text().rstrip()
    nav = retro / "js/navigation.js"
    if nav.is_file() and "history.html" in nav.read_text():
        panel = panel.replace('        <a href="/retro/history.html">History</a>\n', "")
    for page_name in ("dial", "dial9"):
        page = retro / f"{page_name}.html"
        source = page.read_text()
        existing_panel = re.search(r"""id\s*=\s*["']home-spoken-toolbar["']""", source)
        existing_script = re.search(r"""src\s*=\s*["']js/home-messages\.js(?:\?[^"']*)?["']""", source)
        if OPEN not in source:
            if existing_panel or existing_script or CLOSE in source:
                raise ValueError(f"Customized Spoken Messages panel in {page}; merge Image into the existing panel manually")
            source = insert(source, f'    <link rel="stylesheet" href="css/{page_name}.css" />',
                            f'    <link rel="stylesheet" href="css/home-messages.css?v={VERSION}" />')
            source = insert(source, '      <div class="info-box"></div>',
                            f"      {OPEN}\n{panel}\n      {CLOSE}")
            script = re.compile(r'^    <script type="module" src="js/dial\.js(?:\?[^"]*)?"></script>$', re.M)
            source, count = script.subn(
                f'    <script src="js/home-messages.js?v={VERSION}" defer></script>\n'
                f'    <script type="module" src="js/dial.js?v={VERSION}"></script>',
                source,
            )
            if count != 1:
                raise ValueError(f"Cannot locate the Retro dial script in {page}")
        else:
            pattern = re.compile(re.escape(OPEN) + r".*?" + re.escape(CLOSE), re.S)
            source, count = pattern.subn(lambda _: f"{OPEN}\n{panel}\n      {CLOSE}", source)
            if count != 1:
                raise ValueError(f"Cannot locate the marked Retro panel in {page}")
            source = re.sub(r'\?v=spoken-home-[^"]+"', f'?v={VERSION}"', source)
        if (len(re.findall(r"""id\s*=\s*["']home-spoken-toolbar["']""", source)) != 1
                or len(re.findall(r"""src\s*=\s*["']js/home-messages\.js(?:\?[^"']*)?["']""", source)) != 1):
            raise ValueError(f"Duplicate or missing Spoken Messages panel/script in {page}; manual merge required")
        result[page] = source.encode(), page
    home = (ASSETS / "image.js").read_text() + "\n" + (ASSETS / "home.js").read_text()
    if local_gateway:
        home = home.replace("/stargate/do/spoken_messages_mailbox", "/stargate/spoken-mailbox/api")
        home = home.replace("X-SG1-Spoken-Mailbox", "X-Stargate-Mailbox")
        home = home.replace("X-SG1-Spoken-Launch", "X-Stargate-Launch")
    result[retro / "js/home-messages.js"] = home.encode(), dial
    css = (ASSETS / "assets/web/retro/css/home-messages.css").read_bytes()
    result[retro / "css/home-messages.css"] = css, retro / "css/dial.css"
    result.update(history_changes(retro, dial))
    return result


def history_changes(retro, reference):
    assets = ASSETS / "assets/web/retro"
    page = retro / "history.html"
    script = retro / "js/history.js"
    result = {retro / name: ((assets / name).read_bytes(), reference)
              for name in ("js/activity.js", "css/activity.css")}
    if not page.exists() or 'id="sg1-standalone-history"' in page.read_text():
        result[page] = ((assets / "history.html").read_bytes(), reference)
        return result

    source = page.read_text()
    logic = script.read_text()
    options = '''<option value="sg1-all">All events</option>
            <option value="sg1-message">Text messages</option>
            <option value="sg1-image">Images</option>'''
    stylesheet = '<link rel="stylesheet" href="css/activity.css?v=2">'
    module = '<script type="module" src="js/activity.js?v=2"></script>'
    totals = '<span id="sg1-activity-totals" hidden></span>'
    if module not in source:
        for anchor in ('id="view"', 'id="rows"', 'id="status-line"', "js/history.js"):
            if source.count(anchor) != 1:
                raise ValueError(f"Unsupported existing Connection History near {anchor}")
        default_option = re.search(r'<option\s+value="history"(?:\s+selected)?\s*>[^<]*</option>', source)
        if default_option is None:
            raise ValueError("Cannot locate the default Call history option")
        source = insert(source, default_option[0], "            " + options)
        status_line = re.search(r'<p\b[^>]*id="status-line"[^>]*>', source)
        if status_line is None:
            raise ValueError("Cannot locate the Connection History status line")
        source = source[:status_line.start()] + totals + "\n      " + source[status_line.start():]
        source = source.replace("</head>", "  " + stylesheet + "\n</head>", 1)
        source, count = re.subn(r'(<script\b[^>]*src="js/history\.js(?:\?[^"]*)?"[^>]*></script>)',
                                lambda match: module + "\n  " + match[0], source)
        if count != 1:
            raise ValueError("Cannot locate the existing Connection History script")
    for anchor, call in (("function render() {", "render"), ("async function load() {", "load")):
        line = f"  if (window.sg1UnifiedHistory?.{call}()) return;"
        if line not in logic:
            logic = insert(logic, anchor, line)
    original_calls = "fetchJson('/stargate/get/dialing_history')"
    adapted_calls = "(window.sg1UnifiedHistory?.calls() || " + original_calls + ")"
    if adapted_calls not in logic and logic.count(original_calls) == 1:
        logic = logic.replace(original_calls, adapted_calls, 1)
    # Force the edited legacy module to bypass the browser cache.
    source = re.sub(r'(src="js/history\.js)(?:\?[^"]*)?"', r'\1?v=sg1-unified-1"', source)
    result[page] = source.encode(), page
    result[script] = logic.encode(), script
    return result


def apply(target, local_gateway=False):
    files = changes(target, local_gateway)
    backup = target / "backups/spoken-messages-retro-home"
    for path, (data, reference) in files.items():
        if path.exists():
            existing = path.read_bytes()
            if existing == data:
                continue
            copy = backup / path.relative_to(target)
            if not copy.exists():
                copy.parent.mkdir(parents=True, exist_ok=True)
                write_file(copy, existing, path)
        path.parent.mkdir(parents=True, exist_ok=True)
        write_file(path, data, reference)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=Path, default=Path("/home/pi/sg1_v4"))
    parser.add_argument("--local-gateway", action="store_true", help=argparse.SUPPRESS)
    options = parser.parse_args()
    apply(options.target, options.local_gateway)
