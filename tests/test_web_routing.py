"""Integration check for routing and authorization, using a local PHP server."""
from hashlib import sha256
from http.cookiejar import CookieJar, DefaultCookiePolicy
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
from tempfile import TemporaryDirectory
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener


def run():
    digest = lambda key: sha256(key.encode()).hexdigest()
    with TemporaryDirectory() as temp:
        root = Path(temp)
        document = root / "stargate/messages"
        document.mkdir(parents=True)
        for name in ("index.php", "portal_locale.php", "portal_pairing.php"):
            shutil.copyfile(Path(__file__).parents[1] / "web" / name, document / name)
        data = root / "data"
        data.mkdir()
        (data / "config.json").write_text(json.dumps({
            "sender_hash": digest("sender"),
            "pairing_admin_hash": digest("admin"),
            "home_address": [1, 2, 3, 4, 5, 6],
            "bridge_hash": digest("home"),
            "home_send": True,
            "home_sender_hash": digest("home-sender"),
            "gates": {
                "other": {"name": "Druhá brána", "bridge_hash": digest("other"), "enabled": True},
                "disabled": {"name": "Vypnutá brána", "bridge_hash": digest("disabled"), "enabled": False},
                "duplicate": {"name": "Duplicitní klíč", "bridge_hash": digest("home"), "enabled": True},
            },
        }))
        legacy = "a" * 32
        (data / "queue.json").write_text(json.dumps({
            legacy: {"state": "queued", "created": int(time.time()), "text": "Původní zpráva"},
        }))
        with socket.socket() as service:
            service.bind(("127.0.0.1", 0))
            port = service.getsockname()[1]
        process = subprocess.Popen(
            ["php", "-S", f"127.0.0.1:{port}", "-t", str(root)],
            env={**os.environ, "STARGATE_MESSAGE_DATA": str(data)},
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        jar = CookieJar(DefaultCookiePolicy(secure_protocols=("http", "https")))
        http = build_opener(HTTPCookieProcessor(jar))
        http.addheaders = [("Accept-Language", "cs-CZ,cs;q=0.9,en;q=0.5")]
        url = f"http://127.0.0.1:{port}/stargate/messages/"

        def open_page():
            return http.open(url, timeout=2).read().decode()

        def form(action, page, **fields):
            nonce = re.search(r'name="csrf" value="([a-f0-9]+)"', page)[1]
            return http.open(url, urlencode(dict(fields, csrf=nonce, action=action)).encode(),
                             timeout=2).read().decode()

        def api(key, action="claim", payload=None, expected=200):
            request = Request(url + "index.php?bridge=" + action,
                              data=json.dumps(payload or {}).encode(),
                              headers={"X-Stargate-Key": key})
            try:
                with http.open(request, timeout=2) as result:
                    assert expected == result.status
                    return json.load(result)
            except HTTPError as error:
                assert error.code == expected, error.code
                return json.load(error)

        def pairing(action, payload, expected=200, admin="", key=""):
            request = Request(url + "index.php?pairing=" + action,
                              data=json.dumps(payload).encode(),
                              headers={"X-Stargate-Pairing-Admin": admin, "X-Stargate-Key": key})
            try:
                with http.open(request, timeout=2) as result:
                    assert result.status == expected
                    return json.load(result)
            except HTTPError as error:
                assert error.code == expected, error.code
                return json.load(error)

        try:
            for attempt in range(20):
                try:
                    page = open_page()
                    break
                except URLError:
                    time.sleep(0.1)
            else:
                raise RuntimeError("PHP fixture did not start")
            def dispatch(key, state="idle"):
                return api(key, "dispatch", {"state": state})

            address = [7, 8, 9, 10, 11, 12]
            pairing("invite", {"address": address}, 401)
            pairing("invite", {"address": [7] * 6}, 400, "admin")
            invite = pairing("invite", {"address": address}, admin="admin")["invite"]
            enrollment = {"invite": invite, "name": "Test FAN", "address": address,
                          "bridge_hash": digest("fan-secret")}
            pairing("redeem", dict(enrollment, address=[8, 9, 10, 11, 12, 13]), 403)
            gate_id = pairing("redeem", enrollment)["gate"]
            assert pairing("redeem", enrollment)["gate"] == gate_id
            pairing("redeem", dict(enrollment, bridge_hash=digest("wrong")), 403)
            api("fan-secret", "launch", expected=409)
            dispatch("fan-secret")
            assert re.fullmatch(r"[a-f0-9]{64}", api("fan-secret", "launch")["ticket"])
            pairing("revoke", {"gate": gate_id}, admin="admin")
            api("fan-secret", "launch", expected=401)

            automatic = {"address": [13, 14, 15, 16, 17, 18], "name": "Automatic FAN",
                         "bridge_hash": digest("automatic-secret")}
            pairing("subspace-invite", automatic, 401, key="other")
            pairing("subspace-invite", dict(automatic, address=[1, 2, 3, 4, 5, 6]), 409, key="home")
            code = pairing("subspace-invite", automatic, key="home")["invite"]
            registration = dict(automatic, invite=code)
            pairing("redeem", dict(registration, bridge_hash=digest("wrong")), 403)
            pairing("redeem", dict(registration, name="Different name"), 403)
            automatic_gate = pairing("redeem", registration)["gate"]
            assert pairing("subspace-invite", automatic, key="home")["invite"] == code
            assert pairing("redeem", registration)["gate"] == automatic_gate
            pairing("subspace-invite", dict(automatic, bridge_hash=digest("replacement")), 409, key="home")
            pairing("revoke", {"gate": automatic_gate}, admin="admin")
            pairing("subspace-invite", automatic, 409, key="home")
            pairing("redeem", registration, 403)

            assert "Cílová brána" not in page
            assert 'href="http://stargate.local/config.htm"' in page
            with http.open(url + "?lang=en", timeout=2) as localized:
                assert 'lang="en"' in localized.read().decode()
            with http.open(url + "?lang=cs", timeout=2) as localized:
                page = localized.read().decode()
            assert 'lang="cs"' in page
            assert dispatch("home") == {"relaying": True, "released": 1}
            assert dispatch("other") == {"relaying": False, "released": 0}
            api("other", "launch", expected=403)
            api("wrong", "launch", expected=401)
            ticket = api("home", "launch")["ticket"]
            gate_browser = build_opener(HTTPCookieProcessor(
                CookieJar(DefaultCookiePolicy(secure_protocols=("http", "https")))
            ))
            gate_browser.addheaders = [("Accept-Language", "cs-CZ,cs;q=0.9")]
            fields = urlencode({"action": "gate_login", "ticket": ticket,
                                "settings_origin": "http://stargate-test.local:8080"}).encode()
            with gate_browser.open(url, fields, timeout=2) as res:
                from_gate = res.read().decode()
            assert "Přihlášeno z brány Home Stargate" in from_gate
            assert 'href="http://stargate-test.local:8080/config.htm"' in from_gate
            assert "Zpět na nastavení" in from_gate
            invalid_ticket = api("home", "launch")["ticket"]
            invalid_fields = urlencode({"action": "gate_login", "ticket": invalid_ticket,
                                        "settings_origin": "javascript:alert(1)"}).encode()
            invalid_browser = build_opener(HTTPCookieProcessor(
                CookieJar(DefaultCookiePolicy(secure_protocols=("http", "https")))
            ))
            with invalid_browser.open(url, invalid_fields, timeout=2) as res:
                invalid_origin_page = res.read().decode()
            assert 'href="http://stargate.local/config.htm"' in invalid_origin_page
            assert "javascript:alert(1)" not in invalid_origin_page
            assert "Cílová brána" in from_gate and "Druhá brána" in from_gate
            sender_nonce = re.search(r'name="csrf" value="([a-f0-9]+)"',from_gate)[1]
            sender_fields = urlencode({"action":"send","csrf":sender_nonce,"gate":"other",
                                       "text":"Ověřený odesílatel","sender":"Forged name","spoken_language":"en"}).encode()
            with gate_browser.open(url, sender_fields, timeout=2) as res:
                assert "Čeká na bránu" in res.read().decode()
            assert dispatch("home")["released"] == 1
            attributed = api("other")["job"]
            assert attributed["sender"] == {"id":"home","name":"Home Stargate"}
            assert attributed["lang"] == "en"
            assert api("other","finish",{"id":attributed["id"],"outcome":"accepted"}) == {"updated":True}
            try:
                http.open(url, fields, timeout=2)
                raise AssertionError("Replayed ticket accepted")
            except HTTPError as error:
                assert error.code == 401
            expired = api("home", "launch")["ticket"]
            snapshot = json.loads((data / "queue.json").read_text())
            snapshot["routing"]["tickets"][digest(expired)]["until"] -= 46
            (data / "queue.json").write_text(json.dumps(snapshot))
            try:
                http.open(url, urlencode({"action": "gate_login", "ticket": expired}).encode(), timeout=2)
                raise AssertionError("Expired ticket accepted")
            except HTTPError as error:
                assert error.code == 401
            try:
                form("login", page, password="home")
                raise AssertionError("The bridge token authenticated as a web sender")
            except HTTPError as error:
                assert error.code == 401
            named = form("login", open_page(), password="home-sender")
            assert "Přihlášeno z brány Home Stargate" in named
            page = form("login", open_page(), password="sender")
            assert "Home Stargate" in page and "Druhá brána" in page
            assert "Vypnutá brána" not in page and "Duplicitní klíč" not in page
            api("disabled", expected=401)
            api("invalid", expected=401)
            assert api("other") == {"job": None}
            home_job = api("home")["job"]
            assert home_job["id"] == legacy
            assert api("home") == {"job": None}
            result = form("send", page, gate="disabled", text="Zamítnutá zpráva")
            assert "Vybraná brána nepřijímá zprávy" in result
            result = form("send", page, gate="other", text="Zpráva pro druhou bránu")
            assert "Čeká na bránu." in result and 'value="other" selected>' in result
            assert api("other") == {"job": None}
            assert dispatch("other") == {"relaying": False, "released": 0}
            snapshot = json.loads((data / "queue.json").read_text())
            snapshot["routing"]["until"] -= 20
            snapshot["routing"]["presence"]["home"]["seen"] -= 20
            (data / "queue.json").write_text(json.dumps(snapshot))
            assert dispatch("other") == {"relaying": True, "released": 1}
            assert dispatch("home") == {"relaying": False, "released": 0}
            other_job = api("other")["job"]
            assert other_job["text"] == "Zpráva pro druhou bránu"
            assert other_job["sender"] == {"id":None,"name":"Webový formulář"}
            assert api("home") == {"job": None}
            assert api("other") == {"job": None}
            receipt = {"id": other_job["id"], "outcome": "accepted"}
            assert api("home", "finish", receipt, expected=409) == {"updated": False}
            assert api("other", "finish", receipt) == {"updated": True}
            assert api("other", "finish", receipt) == {"updated": True}
            assert "Brána přijala text k přečtení." in open_page()
            assert api("other") == {"job": None}
            assert dispatch("other", "disabled") == {"relaying": False, "released": 0}
            assert "Druhá brána</option>" not in open_page()
            assert dispatch("home") == {"relaying": True, "released": 0}
            api("wrong", "recipients", expected=401)
            api("other", "recipients", expected=403)
            dispatch("other", "busy")
            assert any(row["id"] == "other" and row["busy"] for row in api("home", "recipients")["recipients"])
            request = {"id": "c" * 32, "recipient": "other", "language": "cs", "text": "Test z kruhu"}
            api("home", "send", request, 409)
            dispatch("other")
            assert api("home", "send", request)["status"] == "queued"
            assert api("home", "send", request)["status"] == "queued"
            api("home", "send", dict(request, text="Different"), 409)
            assert dispatch("home")["released"] == 1
            job = api("other")["job"]
            assert job["text"] == request["text"] and job["sender"]["id"] == "home"
            assert api("other", "finish", {"id": job["id"], "outcome": "accepted"})["updated"]
            assert api("home", "status", {"id": request["id"]}) == {"status": "accepted", "done": True}
            assert api("home", "send", request)["status"] == "accepted"
            assert api("other") == {"job": None}
            langs = lambda: {row["id"]: row["languages"] for row in api("home", "recipients")["recipients"]}
            assert set(langs()["other"]) == {"en", "cs"}
            assert api("other", "dispatch", {"state": "idle", "languages": ["de", "pl"]})["released"] == 0
            assert langs()["other"] == ["de", "pl"]
            api("other", "dispatch", {"state": "idle", "languages": ["xx"]}, 400)
            french = {"id": "d" * 32, "recipient": "other", "language": "fr", "text": "Bonjour"}
            assert api("home", "send", french, 409)["error"] == "recipient_language_unsupported"
            polish = dict(french, language="pl", text="Dzień dobry")
            assert api("home", "send", polish)["status"] == "queued"
            assert dispatch("home")["released"] == 1
            job = api("other")["job"]
            assert job["lang"] == "pl" and job["text"] == "Dzień dobry"
            assert api("other", "finish", {"id": job["id"], "outcome": "accepted"})["updated"]
            actual = form("send", open_page(), gate="other", text="Bonjour", spoken_language="fr")
            assert "Vybraná brána neumí tento jazyk přečíst." in actual
            api("other", "dispatch", {"state": "idle", "languages": []})
            assert langs()["other"] == []
            dispatch("other")
            assert set(langs()["other"]) == {"en", "cs"}
            api("other", "dispatch", {"state": "idle", "languages": ["nl", "sv"]})
            assert langs()["other"] == ["nl", "sv"]
            for index, code, text in ((1, "nl", "Goedemorgen"), (2, "sv", "God morgon")):
                req = {"id": f"{index:032x}", "recipient": "other", "language": code, "text": text}
                assert api("home", "send", req)["status"] == "queued"
                assert dispatch("home")["released"] == 1
                job = api("other")["job"]
                assert job["lang"] == code and job["text"] == text
                assert api("other", "finish", {"id": job["id"], "outcome": "accepted"})["updated"]
            print("Passed: legacy queue, presence, lease failover without preemption, scoped claims no delivery replay, and single-use expiring login tickets.")
        finally:
            process.terminate()
            process.wait(timeout=5)


if __name__ == "__main__":
    run()
