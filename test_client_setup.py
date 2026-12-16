import shlex
import tempfile
import unittest
from pathlib import Path

from tools.client_setup import commands, shell_command


class ClientSetupTests(unittest.TestCase):
    def test_absolute_paths_same_state_and_safe_preview(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Flow user's space"
            python = root / ".venv" / "python"
            for client in ("codex", "claude"):
                plan = commands(client, python, root)
                install = plan["install"]
                self.assertEqual(install[-3:], ["--", str(python), str(root / "bridge.py")])
                self.assertIn(f"FLOW_BRIDGE_DIR={root / 'local-state'}", install)
                self.assertIn("FLOW_BRIDGE_MODE=core", install)
                self.assertNotIn("live-media", install)
                self.assertEqual(shlex.split(shell_command(install, "posix")), install)
                self.assertIn("Flow user''s space", shell_command(install, "powershell"))
                self.assertFalse(root.exists())
                if client == "claude":
                    self.assertIn("--scope", install)
                    self.assertIn("user", install)
                    self.assertIn("user", plan["remove"])


if __name__ == "__main__":
    unittest.main()
