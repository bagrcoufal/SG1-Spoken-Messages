import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from sender_launch import launch_browser, start_sender_socket


class SenderLaunchTests(unittest.TestCase):
    def test_browser_ticket_and_apache_client_guard(self):
        ticket = "a" * 64
        portal = "https://example.com/stargate/messages/"
        origin = "http://stargate.local"
        request = Mock(return_value={"ticket": ticket})
        with TemporaryDirectory() as work:
            socket_path = Path(work) / "sender.sock"
            bridge = start_sender_socket(portal + "index.php", origin, "192.168.5.0/24", request, path=socket_path)
            cfg = {"audio_spoken_messages_enabled": True, "audio_spoken_messages_url": ""}
            class Handler(BaseHTTPRequestHandler):
                stargate = SimpleNamespace(cfg=cfg)
                def do_POST(self):
                    launch_browser(self)
                def log_message(self, *_):
                    pass

            with HTTPServer(("127.0.0.1", 0), Handler) as web, patch("sender_launch.SOCKET", socket_path):
                thread = Thread(target=web.serve_forever)
                thread.start()
                url = f"http://127.0.0.1:{web.server_port}/do/spoken_messages_launch"
                def launch(page, client, status, marker="1"):
                    headers = {"Origin": page, "X-Forwarded-For": client, "X-SG1-Spoken-Launch": marker}
                    req = Request(url, data=b"", headers=headers)
                    try:
                        with urlopen(req, timeout=3) as reply:
                            self.assertEqual(reply.status, status)
                            return json.load(reply)
                    except HTTPError as error:
                        with error:
                            self.assertEqual(error.code, status)
                            return json.load(error)
                try:
                    self.assertEqual(socket_path.stat().st_mode & 0o777, 0o660)
                    self.assertEqual(launch(origin, "192.168.5.8", 200), {"ticket": ticket, "url": portal})
                    launch("https://other.example", "192.168.5.8", 403)
                    launch(origin, "192.168.5.8, 198.51.100.8", 403)
                    launch(origin, "192.168.5.8", 403, marker="0")
                    cfg["audio_spoken_messages_url"] = "https://other.example/"
                    launch(origin, "192.168.5.8", 403)
                    cfg["audio_spoken_messages_url"] = ""
                    cfg["audio_spoken_messages_enabled"] = False
                    launch(origin, "192.168.5.8", 403)
                    request.assert_called_once_with("launch", {})
                finally:
                    web.shutdown()
                    thread.join(3)
                    bridge.shutdown()
                    bridge.server_close()


if __name__ == "__main__":
    unittest.main()
