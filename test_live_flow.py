import asyncio
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

BRIDGE=Path(__file__).with_name("bridge.py")
PROJECT="https://flow.google.com/project/11111111-1111-1111-1111-111111111111"
SESSION="bbbbbbbb-bbbb-4bbb-bbbb-bbbbbbbbbbbb"
PNG=base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+WqJ0AAAAASUVORK5CYII=")

class LiveFlow(unittest.TestCase):
    def test_live_authorization_one_attempt_and_local_download(self):
        with tempfile.TemporaryDirectory() as d:
            asyncio.run(self.exercise(Path(d)))

    def test_antigravity_direct_download(self):
        with tempfile.TemporaryDirectory() as d:
            asyncio.run(self.exercise(Path(d),direct=True))

    async def exercise(self,root,direct=False):
        fallback=root/"download"
        fallback.mkdir()
        brain=root/"brain"
        downloads=brain/SESSION/"browser_sandbox"/"downloads" if direct else fallback
        if direct:
            downloads.mkdir(parents=True)
        selection={"browser_session_id":SESSION} if direct else {}
        (downloads/"old.png").write_bytes(PNG)
        env={**os.environ,"FLOW_BRIDGE_DIR":str(root/"data"),"FLOW_BRIDGE_DOWNLOAD_DIR":str(fallback),"FLOW_BRIDGE_ANTIGRAVITY_BRAIN":str(brain),
             "FLOW_BRIDGE_MODE":"live-image","PYTHONUTF8":"1"}
        p=StdioServerParameters(command=sys.executable,args=[str(BRIDGE)],env=env)
        async with stdio_client(p) as (r,w):
            async with ClientSession(r,w) as s:
                await s.initialize()
                all_tools={t.name for t in (await s.list_tools()).tools}
                self.assertIn("flow_image_plan",all_tools)
                self.assertNotIn("pilot_attempt",all_tools)
                d=await s.call_tool("draft_job",{"service":"flow","title":"Fake live contract","prompt":"Light blue glass."})
                job=d.structured_content["id"]
                async def req(name,**kw):
                    return await s.call_tool("flow_image_"+name,{"job_id":job,**kw})
                self.assertTrue((await req("plan")).is_error)
                subprocess.run([sys.executable,str(BRIDGE),"authorize-flow-image",job],
                               env=env,capture_output=True,check=True)
                plan=(await req("plan")).structured_content
                self.assertEqual(plan["required_credits"],0)
                self.assertEqual(plan["required_outputs"],1)
                self.assertEqual(plan["prompt_as_data"],"Light blue glass.")
                self.assertEqual(plan["browser_profile"],"text_first_v1")
                for safeguard in ("text/accessibility snapshot", "never guess a quote",
                                  "flow_image_arm", "Never poll with screenshots",
                                  "outcome_unknown", "never click Generate again",
                                  "flow_image_collect"):
                    self.assertIn(safeguard,plan["instructions"])
                for project, count, cost in (("https://example.test",1,0),(PROJECT,2,0),(PROJECT,1,5)):
                    self.assertTrue((await req("arm",project_url=project,outputs=count,credits=cost)).is_error)
                armed=await req("arm",project_url=PROJECT,outputs=1,credits=0)
                self.assertEqual(armed.structured_content["state"],"outcome_unknown")
        async with stdio_client(p) as (r,w):
            async with ClientSession(r,w) as s:
                await s.initialize()
                self.assertTrue((await req("arm",project_url=PROJECT,outputs=1,credits=0)).is_error)
                for f in ("../new.png","old.png","absent.png"):
                    self.assertTrue((await req("collect",project_url=PROJECT,download_name=f,**selection)).is_error)
                (downloads/"new.png").write_bytes(PNG)
                if direct:
                    for bad in ("../x","aaaaaaaa-aaaa-4aaa-aaaa-aaaaaaaaaaaa"):
                        self.assertTrue((await req("collect",project_url=PROJECT,download_name="new.png",
                                                   browser_session_id=bad)).is_error)
                    self.assertFalse((fallback/"new.png").exists())
                good=await req("collect",project_url=PROJECT,download_name="new.png",**selection)
                self.assertEqual(good.structured_content["state"],"imported")
                self.assertEqual(good.structured_content["filename"],"result.png")
                self.assertTrue((await req("collect",project_url=PROJECT,download_name="new.png",**selection)).is_error)
