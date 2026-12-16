import asyncio
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from tools import antigravity_setup as setup


class GlobalConfigTests(unittest.TestCase):
    def test_preserves_unrelated_entries_and_removes_only_owned_entry(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "mcp_config.json"
            value = {"mcpServers": {"other": {"command": "example"}}, "unrelated": {"keep": True}}
            path.write_text(json.dumps(value), encoding="utf-8")
            entry = setup.desired(Path(sys.executable), setup.ROOT)
            self.assertEqual(setup.change(path, entry, "install"), "registered")
            self.assertEqual(setup.change(path, entry, "install"), "already_registered")
            changed = json.loads(path.read_bytes())
            changed["unrelated"]["later_change"] = True
            path.write_text(json.dumps(changed), encoding="utf-8")
            self.assertEqual(setup.change(path, entry, "remove"), "removed")
            self.assertEqual(json.loads(path.read_bytes()), {
                "mcpServers": value["mcpServers"], "unrelated": {"keep": True, "later_change": True}})
            self.assertEqual(len(list(path.parent.glob("*.flow-bridge-backup-*"))), 2)

    def test_refuses_conflict_unowned_entry_bad_json_and_lock(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "mcp_config.json"
            entry = setup.desired(Path(sys.executable), setup.ROOT)
            for bad in (b'{"x":1,"x":2}', b'{"x":NaN}', b'{"mcpServers":[]}',
                        b'{"mcpServers":{"flow_bridge":{"command":"other"}}}',
                        json.dumps({"mcpServers":{"flow_bridge":entry}}).encode()):
                path.write_bytes(bad)
                with self.assertRaises(ValueError):
                    setup.change(path, entry, "install")
                self.assertEqual(path.read_bytes(), bad)
            path.write_text("{}", encoding="utf-8")
            path.with_name(path.name + ".flow-bridge.lock").touch()
            with self.assertRaises(FileExistsError):
                setup.change(path, entry, "install")
            self.assertEqual(path.read_text(), "{}")

    def test_modes_limit_eager_tools(self):
        for mode, extra in setup.MODES.items():
            entry = setup.desired(Path(sys.executable), setup.ROOT, mode)
            self.assertEqual(entry["env"]["FLOW_BRIDGE_MODE"], mode)
            self.assertEqual(set(entry["enabledTools"]), set(setup.TOOLS + extra))
            self.assertEqual(set(entry["tools"]), set(entry["enabledTools"]))
            self.assertTrue(all(tool["eager"] for tool in entry["tools"].values()))

    def test_core_mode_from_another_workspace(self):
        with TemporaryDirectory() as d:
            asyncio.run(self.verify_core(d))

    async def verify_core(self, dirname):
        params = StdioServerParameters(
            command=sys.executable, args=[str(setup.ROOT / "bridge.py")], cwd=dirname,
            env={**os.environ, "FLOW_BRIDGE_DIR":str(Path(dirname)/"state"),
                 "FLOW_BRIDGE_MODE":"core", "PYTHONUTF8":"1"})
        async with stdio_client(params) as (r,w):
            async with ClientSession(r,w) as s:
                await s.initialize()
                self.assertEqual({t.name for t in (await s.list_tools()).tools},set(setup.TOOLS))
                result=await s.call_tool("draft_job",{"service":"flow","title":"core fixture","prompt":"local sample"})
                self.assertFalse(result.is_error)
                job=result.structured_content["id"]
                blocked=await s.call_tool("pilot_claim",{"job_id":job,"client":"antigravity_app"})
                self.assertTrue(blocked.is_error)
                handoff=await s.call_tool("browser_handoff",{"job_id":job,"client":"antigravity_app"})
                self.assertFalse(handoff.structured_content["limits"]["may_generate"])
