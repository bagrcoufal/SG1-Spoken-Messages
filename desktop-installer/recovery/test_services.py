from services import Services, Conflict
import tempfile, unittest
from pathlib import Path
from unittest.mock import Mock


class Test(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=".")
        self.addCleanup(tmp.cleanup)
        self.n = "sg1-spoken-messages.service"
        self.status = ["missing", "inactive"]
        self.calls = []

        def run(action, name=None, *args):
            if action == "show":
                load = "not-found" if self.status[0] == "missing" else "loaded"
                return f"LoadState={load}\nUnitFileState={self.status[0]}\nActiveState={self.status[1]}"
            self.calls.append(action)
            if action == "disable":
                self.status[0] = "disabled"
            if action == "enable":
                self.status[0] = "enabled"
            if action == "start":
                self.status[1] = "active"
            if action == "stop":
                self.status[1] = "inactive"

        self.s = Services(Path(tmp.name), run)
        self.f = Mock()
        self.inst = {self.n: ["enabled", "active"]}

    def test_new(self):
        self.s.record([self.n])
        self.status = ["enabled", "active"]

        def recover(commit=False):
            if commit:
                self.status = ["missing", "inactive"]
            return ["remove"]

        self.f.uninstall.side_effect = recover
        self.s.restore(self.f, self.inst)
        self.assertFalse(self.calls)
        self.s.restore(self.f, self.inst, True)
        self.assertEqual(self.calls, ["stop", "disable", "daemon-reload"])

    def test_existing(self):
        self.status = ["disabled", "active"]
        self.s.record([self.n])
        self.status = ["enabled", "active"]
        self.s.restore(self.f, self.inst, True)
        self.assertEqual(self.status, ["disabled", "active"])

    def test_drift(self):
        self.s.record([self.n])
        self.status = ["enabled", "inactive"]
        with self.assertRaises(Conflict):
            self.s.restore(self.f, self.inst, True)
        self.assertFalse(self.calls)

    def test_file_failure(self):
        self.s.record([self.n])
        self.status = ["enabled", "active"]
        self.f.uninstall.side_effect = [["remove"], OSError()]
        with self.assertRaises(OSError):
            self.s.restore(self.f, self.inst, True)
        self.assertEqual(self.status, ["enabled", "active"])

    def test_disable_failure(self):
        self.s.record([self.n])
        self.status = ["enabled", "active"]
        run = self.s.run

        def broken(action, *args):
            if action == "disable":
                raise OSError("interrupted")
            return run(action, *args)

        self.s.run = broken
        events = []
        with self.assertRaises(OSError):
            self.s.restore(self.f, self.inst, True, events.append)
        self.assertEqual(self.status, ["enabled", "active"])
        self.assertEqual(events, [1, 2, 3])
        self.f.uninstall.assert_called_once_with()

    def test_events(self):
        self.status = ["disabled", "active"]
        self.s.record([self.n])
        self.status = ["enabled", "active"]
        events = []
        self.s.restore(self.f, self.inst, False, events.append)
        self.assertEqual(events, [])
        self.s.restore(self.f, self.inst, True, events.append)
        self.assertEqual(events, list(range(1, 9)))

    def test_broken_progress(self):
        self.status = ["disabled", "active"]
        self.s.record([self.n])
        self.status = ["enabled", "active"]
        self.s.restore(self.f, self.inst, True, Mock(side_effect=BrokenPipeError()))
        self.assertEqual(self.status, ["disabled", "active"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
