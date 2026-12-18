"""Verify the inline composer, center-button interception and draft behavior."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import re
import html
import subprocess
import unittest

from test_retro_layout import CHROME, ROOT


@unittest.skipUnless(CHROME, "Chrome or Chromium is required")
class RetroComposerTests(unittest.TestCase):
    def test_center_button_sends_inline_without_dialing(self):
        panel = (ROOT / "retro-home/panel.html").read_text()
        script = (ROOT / "retro-home/home.js").read_text()
        fixture = """<!doctype html><meta charset="utf-8">
<div class="border"><div class="keyboard"><div class="symbol-0">Center</div></div>
""" + panel + """</div><pre id="result">pending</pre>
<script>
const idle = {wormhole_active:false, address_buffer_incoming:[], address_buffer_outgoing:[]};
let liveStatus=idle, sent=[], dialed=0, composeActions=[];
window.fetch = async (url, options={}) => {
  let data;
  if (url.endsWith("dialing_status")) data=liveStatus;
  else if (url.endsWith("spoken_messages_mailbox")) data={messages:[{
    id:"a".repeat(32),sender:"Highlander",peer_id:"highlander",received_at:"2026-12-18T12:00:00Z",
    body:"Test",language:"en",heard:0}],muted_until:null};
  else {
    const body=JSON.parse(options.body);
    composeActions.push(body.action);
    if(body.action==="recipients") data={recipients:[{id:"highlander",label:"Highlander",languages:["en","cs"]}],translators:{opus:["cs-en"]}};
    else if(body.action==="translate") data={text:"Translated test"};
    else if(body.action==="send"){sent.push(body);data={done:true,status:"accepted"};}
    else data={done:true,status:"accepted"};
  }
  return {ok:true,json:async()=>data};
};
window.open = () => { throw Error("Unexpected popup"); };
</script><script>""" + script + """</script><script>
const wait = () => new Promise(resolve=>setTimeout(resolve,30));
const press = () => document.dispatchEvent(new CustomEvent("retro-centre-press",{cancelable:true,detail:{dial:()=>dialed++}}));
(async()=>{
  const results={};
  document.dispatchEvent(new CustomEvent("retro-gate-status",{detail:idle}));
  await wait();
  document.querySelector("[data-reply]").click();
  await wait();
  const form=document.querySelector("#home-spoken-composer");
  results.inline=!form.hidden&&!document.querySelector("#home-spoken-center").hidden&&!document.querySelector("dialog");
  results.reply=form.elements.recipient.value==="highlander";
  form.elements.language.value="en";
  form.elements.language.dispatchEvent(new Event("change"));
  form.elements.translator.value="opus";
  form.elements.translator.dispatchEvent(new Event("change"));
  form.elements.message.value="Test CZ";
  form.elements.message.dispatchEvent(new Event("input"));
  results.intercepted=!press();
  await wait();
  results.sent=sent.length===1&&sent[0].text==="Translated test"&&sent[0].recipient==="highlander";
  results.draftCleared=form.elements.message.value==="";
  form.elements.message.value="Keep draft";
  form.elements.message.dispatchEvent(new Event("input"));
  liveStatus={...idle,wormhole_active:true};
  results.freshCheckIntercepted=!press();
  await wait();
  results.busyFallback=dialed===1&&sent.length===1&&form.elements.message.value==="Keep draft";
  results.busyHidden=form.hidden;
  results.normalDialAllowed=press();
  document.getElementById("result").textContent=JSON.stringify(results);
})().catch(e=>document.getElementById("result").textContent=String(e));
</script>"""
        with TemporaryDirectory() as work:
            page=Path(work)/"composer.html"
            page.write_text(fixture)
            result=subprocess.run([CHROME,"--headless","--disable-gpu","--no-first-run",
                "--virtual-time-budget=3000",f"--user-data-dir={work}/profile","--dump-dom",page.as_uri()],
                capture_output=True,text=True,timeout=60,check=True)
        match=re.search(r'<pre id="result">(.*?)</pre>',result.stdout,re.S)
        self.assertIsNotNone(match)
        checks=json.loads(html.unescape(match.group(1)))
        self.assertTrue(all(checks.values()),checks)
        self.assertEqual(len(checks),9)
