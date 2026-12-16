import asyncio
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
import wave

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

SERVER=str(Path(__file__).with_name("bridge.py"))

class Smoke(unittest.TestCase):
    def test_mcp_handoff(self):
        with TemporaryDirectory() as tmp:
            asyncio.run(self.check(tmp))

    async def check(self,tmp):
        env={**os.environ,"FLOW_BRIDGE_DIR":tmp,"PYTHONUTF8":"1"}
        p=StdioServerParameters(command=sys.executable,args=[SERVER],env=env)
        async with stdio_client(p) as (r,w):
            async with ClientSession(r,w) as s:
                await s.initialize()
                self.assertEqual({t.name for t in (await s.list_tools()).tools},{"draft_job","job_status","browser_handoff","pilot_claim","pilot_attempt","pilot_observe"})
                for name in ("flow","flow_music"):
                    res=await s.call_tool("draft_job",{"service":name,"title":"테스트","prompt":"Original synthetic sound or clip"})
                    self.assertFalse(res.is_error,res)
                    plan=res.structured_content
                    self.assertEqual(plan["external_calls"],0)
                    job=plan["id"]
                    for client in ("codex","claude_code","antigravity_app","antigravity_ide"):
                        h=await s.call_tool("browser_handoff",{"job_id":job,"client":client})
                        self.assertFalse(h.is_error,h)
                        self.assertEqual(h.structured_content["execution_mode"],"preview_only")
                        self.assertFalse(h.structured_content["limits"]["may_generate"])
                        self.assertEqual(h.structured_content["external_calls"],0)
                    out=await s.call_tool("job_status",{"job_id":job})
                    self.assertEqual(out.structured_content["state"],"awaiting_operator")
                    if name=="flow":
                        media=Path(tmp)/"test.png"
                        cmd=[sys.executable,SERVER,"import-result",job,str(media)]
                        media.write_bytes(b"not a png")
                        self.assertNotEqual(subprocess.run(cmd,env=env,capture_output=True).returncode,0)
                        media.write_bytes(base64.b64decode(
                            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+WqJ0AAAAASUVORK5CYII="))
                        result=json.loads(subprocess.check_output(cmd,env=env))
                        self.assertEqual(result["filename"],"result.png")
                        self.assertEqual(result["state"],"imported")
                        self.assertEqual(result["sha256"],(await s.call_tool("job_status",{"job_id":job})).structured_content["sha256"])
                    if name=="flow_music":
                        media=Path(tmp)/"test.wav"
                        media.write_bytes(b"fake")
                        call=[sys.executable,SERVER,"import-result",job,str(media)]
                        self.assertNotEqual(subprocess.run(call,env=env,capture_output=True).returncode,0)
                        with wave.open(str(media),"wb") as f:
                            f.setparams((1,2,8000,0,"NONE","not compressed"))
                            f.writeframes(bytes(1600))
                        result=json.loads(subprocess.check_output(call,env=env))
                        self.assertEqual(result["state"],"imported")
                        same=await s.call_tool("job_status",{"job_id":job})
                        self.assertEqual(result["sha256"],same.structured_content["sha256"])
                        self.assertNotEqual(subprocess.run(call,env=env,capture_output=True).returncode,0)
                bad=await s.call_tool("job_status",{"job_id":"../outside"})
                self.assertTrue(bad.is_error)
