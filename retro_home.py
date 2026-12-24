"""Install the optional Spoken Messages panel on both SG1 Retro dial pages."""
import argparse
from pathlib import Path
import re

from install import write_file

ASSETS = Path(__file__).with_name("retro-home")
VERSION = "spoken-home-11-history"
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
    if nav.is_file() and "/retro/history.html" in nav.read_text():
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


# The official Connection History installer replaces its HTML, JS and CSS
# on every update. Its Retro navigation is modified only to add a menu link.
HISTORY_NAV_HOOK = (
    '\n// SG1 Spoken Messages history extension\n'
    'if (location.pathname.endsWith("/history.html")) {\n'
    '  import("./activity.js?v=3");\n'
    '}\n'
)


def history_changes(retro, reference):
    assets = ASSETS / "assets/web/retro"
    page = retro / "history.html"
    nav = retro / "js/navigation.js"
    result = {retro / name: ((assets / name).read_bytes(), reference)
              for name in ("js/activity.js", "css/activity.css")}
    if not page.exists() or 'id="sg1-standalone-history"' in page.read_text():
        result[page] = ((assets / "history.html").read_bytes(), reference)
    if nav.is_file():
        source = nav.read_text()
        if HISTORY_NAV_HOOK not in source:
            source += HISTORY_NAV_HOOK
        result[nav] = source.encode(), nav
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
