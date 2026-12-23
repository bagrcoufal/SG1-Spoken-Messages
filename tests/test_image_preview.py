"""Private image preview: receiver lifecycle, mailbox and binary framing."""
from hashlib import sha256
from io import BytesIO
import json
import socket
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import spoken_images
from spoken_messages import LOOPBACK, PREFIX, SETTING, SpokenMessages
from sender_launch import authorize


@unittest.skipUnless(spoken_images.available(), "Pillow with WebP support required")
class ImagePreviewTests(unittest.TestCase):
    def setUp(self):
        from PIL import Image
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        gate = SimpleNamespace(
            cfg={SETTING: True, "audio_enable": True, "dialing_incoming_allowed": True},
            base_path=work.name, wormhole_active=False, centre_button_incoming=False,
            centre_button_outgoing=False, address_buffer_incoming=[], address_buffer_outgoing=[],
            fan_gate_incoming_ip=None, log=Mock(), addr_manager=Mock(),
        )
        gate.addr_manager.get_book().get_local_loopback_address.return_value = [5,8,15,34,29,17]
        self.gate = gate
        self.addon = SpokenMessages(gate)
        buffer = BytesIO()
        Image.new("RGB", (480,320), "#2396ae").save(buffer, "WEBP")
        self.image = buffer.getvalue()
        self.job = "a" * 32

    def transfer(self, digest):
        meta = {"id": self.job, "size": len(self.image), "sha256": digest,
                "sender": {"id": "home", "name": "Example gate"}}
        header = PREFIX + "image:" + json.dumps(meta)
        left,right = socket.socketpair()
        left.settimeout(4)
        worker = Thread(target=self.addon.handle,args=(right,LOOPBACK,header), daemon=True)
        worker.start()
        try:
            deadline=monotonic()+2
            while not self.gate.centre_button_incoming and monotonic()<deadline:
                sleep(.01)
            self.assertTrue(self.gate.centre_button_incoming)
            self.assertEqual(self.addon.readiness(),"busy")
            self.gate.wormhole_active="incoming"
            self.assertEqual(left.recv(64),b"IMAGE_READY")
            left.sendall(self.image)
            reply=left.recv(64)
            worker.join(3)
            self.assertFalse(worker.is_alive())
            self.assertFalse(self.gate.wormhole_active)
            self.gate.address_buffer_incoming.clear()
            return reply
        finally:
            left.close()
            right.close()

    def test_receive_and_dhd(self):
        self.assertEqual(self.transfer(sha256(self.image).hexdigest()),b"IMAGE_ACCEPTED")
        mailbox=self.addon.mailbox
        self.assertEqual(spoken_images.read_image(mailbox,self.job),self.image)
        self.assertTrue(mailbox.has_messages())
        self.assertEqual(mailbox.dispatch("home_list",None)[1]["messages"][0]["kind"],"image")
        self.assertEqual(mailbox.dispatch("play_next",None)[1]["kind"],"image")
        self.assertTrue(mailbox.has_messages())
        mailbox.dispatch("image_viewed",self.job)
        self.assertFalse(mailbox.has_messages())

    def test_invalid_checksum_and_nonlocal(self):
        self.assertEqual(self.transfer("0"*64),b"IMAGE_REJECTED")
        self.assertIsNone(spoken_images.read_image(self.addon.mailbox,self.job))
        conn=Mock()
        self.addon.handle(conn,"192.0.2.1",PREFIX+"image:{}")
        conn.sendall.assert_called_once_with(b"forbidden")

    def test_image_authorization(self):
        import ipaddress
        relay=Mock(return_value={"status":"queued"})
        payload={"source":"192.168.1.20","origin":"http://192.168.1.10","sender":"",
                 "image":{"action":"send","recipient":"home","id":self.job}}
        params=(("http://192.168.1.10",),[ipaddress.ip_network("192.168.1.0/24")],
                "https://example.test/",Mock())
        self.assertEqual(authorize(payload,*params,image_request=relay,binary=self.image)[0],200)
        relay.assert_called_once()
        payload["origin"]="https://example.test"
        self.assertEqual(authorize(payload,*params,image_request=relay,binary=self.image)[0],403)
        self.assertEqual(relay.call_count,1)

    def test_sent_image_history(self):
        from base64 import b64decode
        from pathlib import Path
        from sender_launch import SentHistory, authorize_composer
        from unittest.mock import patch
        relay = Mock(return_value={"status":"queued"})
        path = Path(self.gate.base_path) / "sent.sqlite3"
        history = SentHistory(Mock(), path)
        payload = {"id": self.job, "recipient": "home"}
        history.image_request(relay, "send", payload, self.image, history_enabled=False)
        self.assertFalse(path.exists())
        history.image_request(relay, "send", payload, self.image, history_enabled=True)
        history.image_request(relay, "send", payload, self.image, history_enabled=True)
        relay.return_value = {"status":"accepted"}
        history.image_request(relay, "status", payload, history_enabled=True)
        history = SentHistory(Mock(), path)
        status, result = authorize_composer({"action":"sent"}, history, True)
        self.assertEqual(status, 200)
        self.assertEqual(len(result["messages"]), 1)
        row = result["messages"][0]
        self.assertEqual((row["kind"],row["peer_id"],row["state"]), ("image","home","accepted"))
        code, result = authorize_composer({"action":"sent_image_read","id":self.job}, history, True)
        self.assertEqual(code, 200)
        self.assertEqual(b64decode(result["image"]), self.image)
        self.assertEqual(authorize_composer({"action":"sent_image_read","id":self.job},history,False)[0],503)
        with patch.object(spoken_images, "MAX_STORAGE", len(self.image)):
            result = history.image_request(relay, "send", {"id":"b"*32,"recipient":"home"}, self.image, history_enabled=True)
            self.assertEqual(result["history_warning"], "image_history_full")
        self.assertEqual(authorize_composer({"action":"delete_sent","id":self.job},history,True)[0],200)
        self.assertEqual(authorize_composer({"action":"sent_image_read","id":self.job},history,True)[0],404)
        self.assertEqual(history("sent", {})["image_storage"]["used"], 0)
