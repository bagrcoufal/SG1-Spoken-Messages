"""Browser regression for removal preferences across two different gates."""
import html
import json
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

CHROME = shutil.which("chromium") or shutil.which("google-chrome")
if not CHROME and Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome").exists():
    CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


@unittest.skipUnless(CHROME, "Chrome or Chromium is required for wizard checks")
class WizardTest(unittest.TestCase):
    def test_removal_preferences_cannot_follow_another_gate(self):
        ui = Path(__file__).resolve().parents[1] / "ui"
        fixture = """
<script>
const gates=[{address:"192.168.1.10",port:22,name:"Gate A"},{address:"192.168.1.11",port:22,name:"Gate B"}];
window.fetch=async (url,options)=>{
  const job=JSON.parse(options.body);
  let result={ok:true};
  if(job.action==="discover") result={gates};
  if(job.action==="probe") result={trusted:true,fingerprint:"test"};
  if(job.action==="inspect") result={installation:{state:"managed",retro:"present",name:gates.find(g=>g.address===job.address)?.name}};
  if(job.action==="status") result={report:{state:window.testState||"idle",action:window.testAction||"",ready:true,step:window.testState?9:0,lines:[]}};
  if(job.action==="last-report") result={report:null};
  if(job.action==="check"||job.action==="install"){window.testState="succeeded";window.testAction=job.action;}
  return {ok:true,json:async()=>result};
};
</script>
"""
        experiment = """
<pre id="result">pending</pre>
<script>
document.addEventListener("DOMContentLoaded",async()=>{
 const pause=()=>new Promise(r=>setTimeout(r,25));
 const choose=async(ip,manual)=>{
   if(manual){
     get("address").value=ip;
     get("address").dispatchEvent(new Event("input"));
     await probe();
   }else{
     get("gates").value=ip+":22";
     get("gates").dispatchEvent(new Event("change"));
     await pause();
   }
   await inspectInstallation();
   get("operation").value="uninstall";
   updateInstallButton();
 };
 const destructive=()=>{
   get("keep-conversations").checked=false;
   get("reset-pairing").checked=true;
   updateInstallButton();
 };
 const defaults=()=>get("keep-conversations").checked&&!get("reset-pairing").checked&&!settings().deleteConversations&&!settings().resetPairing;
 try{
   await pause();
   const checks={};
   await choose("192.168.1.10",true);
   destructive();
   checks.summary=get("target-gate").textContent.includes("Gate A")&&get("conversation-summary").classList.contains("destructive")&&get("pairing-summary").classList.contains("destructive");
   await run("check");
   checks.sameGatePreview=settings().deleteConversations&&settings().resetPairing&&!get("install").disabled;
   await choose("192.168.1.11",true);
   checks.manualReset=defaults()&&get("install").disabled&&get("target-gate").textContent.includes("Gate B");
   destructive();
   await choose("192.168.1.10",false);
   checks.discoveryReset=defaults()&&get("install").disabled;
   destructive();
   await run("check");
   await run("install");
   checks.completedReset=defaults()&&get("install").disabled;
   checks.version=document.querySelector(".version-label").textContent.includes("1.15 beta");
   checks.existingRetro=get("retro-address").value==="http://192.168.1.10/retro/dial.html"&&!get("retro-destination").hidden;
   get("address").value="192.168.1.12";get("port").value="22";
   resetHost();showInstallation({state:"clean",retro:"absent",name:"Gate C"});
   get("install-retro").checked=true;updateInstallButton();
   checks.plannedRetro=get("retro-address").value==="http://192.168.1.12/retro/dial.html"&&!get("retro-destination").hidden;
   document.getElementById("result").textContent=JSON.stringify(checks);
 }catch(e){document.getElementById("result").textContent=String(e);}
});
</script>"""
        with TemporaryDirectory() as work:
            folder=Path(work)
            shutil.copytree(ui,folder/"ui")
            page=folder/"ui/index.html"
            text=page.read_text().replace("<body>","<body>"+fixture).replace("</body>",experiment+"</body>")
            page.write_text(text)
            result=subprocess.run([CHROME,"--headless","--disable-gpu","--no-first-run",
                "--virtual-time-budget=3000",f"--user-data-dir={work}/profile","--dump-dom",page.as_uri()],
                capture_output=True,text=True,timeout=60,check=True)
        match=re.search(r'<pre id="result">(.*?)</pre>',result.stdout,re.S)
        self.assertIsNotNone(match)
        checks=json.loads(html.unescape(match.group(1)))
        self.assertEqual(len(checks),8)
        self.assertTrue(all(checks.values()),checks)
