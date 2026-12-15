"""Browser regression check for the scaled Retro message panel.

Run with python3 -m unittest discover -s tests. Chrome is optional.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]
CHROME = os.environ.get("CHROME_BIN") or shutil.which("chromium") or shutil.which("google-chrome")
if not CHROME and Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome").exists():
    CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


@unittest.skipUnless(CHROME, "Chrome or Chromium is required for the layout check")
class RetroLayoutTests(unittest.TestCase):
    def test_fill_screen_and_panel(self):
        source = (ROOT / "retro-home/home.js").read_text()
        start = source.index("  function installMessageLayout(")
        end = source.index("  const fitMessages = installMessageLayout", start)
        layout = source[start:end]
        fixture = """<!doctype html><meta charset="utf-8">
<style>
body { margin: 0 }
.border { position: relative; border: 3px solid; overflow: hidden; transform-origin: center }
.ring-3 { position: absolute; left: 26.3%; top: 17.9%; width: 46%; height: 62%;
  transform-origin: center }
.home-spoken-visible .ring-3 { scale: 1.14 }
.home-spoken-center { position: absolute; transform: translate(-50%, -50%); overflow: auto }
.home-spoken-toolbar { position: fixed; transform: translateX(-50%); display: flex; padding: 5px 10px }
</style>
<div class="border">
 <div class="gate ring-3"><svg width="100%" height="100%" viewBox="0 0 674 670">
 <circle class="sg1-ring-border" cx="336.5" cy="335.5" r="251"/>
 <circle class="sg1-ring-border" cx="336.5" cy="335.5" r="281.5"/>
 </svg></div>
 <section class="home-spoken-center">Message</section>
</div>
<div class="home-spoken-toolbar">Send · Inbox · Mute</div>
<pre id="result">pending</pre>
<script>
// Headless virtual time does not consistently deliver compositor animation frames.
window.requestAnimationFrame = callback => setTimeout(callback, 0);
""" + layout + """
const frame = document.querySelector('.border');
const center = document.querySelector('.home-spoken-center');
const toolbar = document.querySelector('.home-spoken-toolbar');
const schedule = installMessageLayout(frame, toolbar, center);
const failures = [];
let checks = 0;
const cases = [];
for (const [w,h] of [[320,568],[390,844],[768,1024],[1024,768],[1280,720],[1440,900],[1920,1080]])
  for (const scale of [1, 1.4, 2])
    for (const visible of [false, true])
      for (const named of [false, true]) cases.push({w,h,scale,visible,named});
function run() {
  const c = cases.shift();
  if (!c) {
    document.getElementById('result').textContent = JSON.stringify({checks, failures});
    return;
  }
  frame.style.width = Math.min(c.w * .98, 980) + 'px';
  frame.style.height = Math.min(Math.min(c.w,c.h) * .72, 720) + 'px';
  frame.style.scale = c.scale;
  for (const circle of frame.querySelectorAll('circle'))
    circle.classList.toggle('sg1-ring-border', c.named);
  frame.classList.toggle('home-spoken-visible', c.visible);
  schedule();
  setTimeout(() => {
    const [inner, outer] = frame.querySelectorAll('circle');
    const r = inner.getBoundingClientRect(), p = center.getBoundingClientRect();
    const o = outer.getBoundingClientRect(), t = toolbar.getBoundingClientRect();
    const sx = frame.getBoundingClientRect().width / frame.offsetWidth;
    const dx = Math.abs(p.left + p.width/2 - r.left - r.width/2);
    const dy = Math.abs(p.top + p.height/2 - r.top - r.height/2);
    const above = o.top - t.height - 8;
    const below = o.bottom + 8;
    const expected = above >= 4 ? above : below + t.height <= document.documentElement.clientHeight - 4 ? below : 4;
    const gap = Math.abs(t.top - expected);
    checks += 3;
    if (dx > 1 || dy > 1 || gap > 1) failures.push({c,dx,dy,gap});
    run();
  }, 50);
}
run();
</script>"""
        with TemporaryDirectory() as work:
            page = Path(work) / "fixture.html"
            page.write_text(fixture)
            result = subprocess.run(
                [CHROME, "--headless", "--disable-gpu", "--no-first-run",
                 "--run-all-compositor-stages-before-draw", "--virtual-time-budget=10000",
                 f"--user-data-dir={work}/profile", "--dump-dom", page.as_uri()],
                capture_output=True, text=True, timeout=60, check=True,
            )
        import html
        import re
        match = re.search(r'<pre id="result">(.*?)</pre>', result.stdout, re.S)
        self.assertIsNotNone(match, result.stderr[-1000:])
        report = json.loads(html.unescape(match.group(1)))
        self.assertEqual(report["checks"], 252)
        self.assertEqual(report["failures"], [])
