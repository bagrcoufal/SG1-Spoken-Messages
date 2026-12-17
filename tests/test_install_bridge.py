from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import install_bridge


class BridgeUpgradeTests(unittest.TestCase):
    def setUp(self):
        work = Path(self.enterContext(TemporaryDirectory()))
        self.source = work / "package"
        self.source.mkdir()
        for file in install_bridge.SOURCE.glob("*.py"):
            shutil.copyfile(file, self.source / file.name)
        shutil.copyfile(install_bridge.SOURCE / install_bridge.SERVICE, self.source / install_bridge.SERVICE)

        self.bridge = work / "bridge"
        self.systemd = work / "systemd"
        self.systemd.mkdir()
        self.environment = work / "bridge.env"
        self.unit = self.systemd / install_bridge.SERVICE
        self.program = self.bridge / "bridge.py"
        self.endpoint = "https://example.test/spoken/"
        self.enterContext(patch.multiple(install_bridge, SOURCE=self.source, BRIDGE=self.bridge,
                                         SYSTEMD=self.systemd, ENVIRONMENT=self.environment))
        self.systemctl = self.enterContext(patch("install_bridge.subprocess.run"))

    def test_upgrades_stock_unit_and_tracks_subsequent_package_updates(self):
        packaged = (self.source / self.unit.name).read_text()
        self.unit.write_text(packaged.replace("After=network-online.target",
                                              "After=network-online.target stargate.service"))
        install_bridge.install_bridge(self.endpoint)
        self.assertEqual(self.unit.read_text(), packaged)
        self.assertNotIn("stargate.service", self.unit.read_text())
        self.assertNotIn("expressvpn.service", self.unit.read_text())

        updated = self.program.read_text() + "\n# Next packaged version\n"
        (self.source / self.program.name).write_text(updated)
        install_bridge.install_bridge(self.endpoint)
        self.assertEqual(self.program.read_text(), updated)
        self.systemctl.assert_any_call(["systemctl", "enable", self.unit.name], check=True)
        self.systemctl.assert_called_with(["systemctl", "restart", self.unit.name], check=True)

    def test_keeps_existing_highlander_unit_transport_environment_and_drop_in(self):
        self.bridge.mkdir()
        custom_program = "from highlander_vpn import request_json\n"
        self.program.write_text(custom_program)
        custom_unit = (self.source / self.unit.name).read_text().replace(
            "network-online.target", "network-online.target expressvpn.service"
        )
        self.unit.write_text(custom_unit)
        environment = f"STARGATE_MESSENGER_URL={self.endpoint}\nHTTPS_PROXY=http://127.0.0.1:8081\n"
        self.environment.write_text(environment)
        drop_in = self.systemd / f"{self.unit.name}.d" / "vpn.conf"
        drop_in.parent.mkdir()
        drop_in.write_text("[Unit]\nWants=expressvpn.service\nAfter=expressvpn.service\n")
        drop_in_content = drop_in.read_bytes()

        install_bridge.install_bridge(self.endpoint)

        self.assertEqual(self.program.read_text(), custom_program)
        self.assertEqual(self.unit.read_text(), custom_unit)
        self.assertEqual(self.environment.read_text(), environment)
        self.assertEqual(drop_in.read_bytes(), drop_in_content)

    def test_keeps_transport_edited_after_a_managed_install(self):
        install_bridge.install_bridge(self.endpoint)
        custom_program = self.program.read_text() + "\n# Local transport override\n"
        self.program.write_text(custom_program)
        (self.source / self.program.name).write_text("# Next packaged version\n")

        install_bridge.install_bridge(self.endpoint)

        self.assertEqual(self.program.read_text(), custom_program)

    def test_refuses_a_modified_helper_before_updating_any_file(self):
        install_bridge.install_bridge(self.endpoint)
        helper = self.bridge / "spoken_translation.py"
        helper.write_text("# local translation customizations\n")
        original_program = self.program.read_bytes()
        (self.source / self.program.name).write_text("# new receiver\n")
        self.systemctl.reset_mock()

        with self.assertRaisesRegex(ValueError, "Locally modified receiver helper"):
            install_bridge.install_bridge(self.endpoint)

        self.assertEqual(helper.read_text(), "# local translation customizations\n")
        self.assertEqual(self.program.read_bytes(), original_program)
        self.systemctl.assert_not_called()

    def test_rejects_directory_at_helper_destination_before_writing(self):
        self.bridge.mkdir()
        conflict = self.bridge / "spoken_translation.py"
        conflict.mkdir()

        with self.assertRaisesRegex(ValueError, "Unexpected receiver installation destination"):
            install_bridge.install_bridge(self.endpoint)

        self.assertEqual(list(self.bridge.iterdir()), [conflict])
        self.assertFalse(self.unit.exists())
        self.systemctl.assert_not_called()

    def test_upgrades_an_untracked_packaged_helper_and_retains_backup(self):
        self.bridge.mkdir()
        helper = self.bridge / "spoken_translation.py"
        old = (self.source / helper.name).read_bytes()
        helper.write_bytes(old)
        (self.source / helper.name).write_bytes(old + b"\n# new version\n")

        install_bridge.install_bridge(self.endpoint)

        self.assertNotEqual(helper.read_bytes(), old)
        backups = list((self.bridge / ".pre-upgrade").glob("*/spoken_translation.py"))
        self.assertEqual([backup.read_bytes() for backup in backups], [old])
