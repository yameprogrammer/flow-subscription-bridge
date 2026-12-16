import asyncio
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
import wave

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

SERVER = str(Path(__file__).with_name("bridge.py"))

class PilotTest(unittest.TestCase):
    def test_two_agent_recovery(self):
        with TemporaryDirectory() as path:
            asyncio.run(self.exercise(Path(path)))

    async def exercise(self, path):
        env = {**os.environ, "FLOW_BRIDGE_DIR":str(path), "PYTHONUTF8":"1"}
        params = StdioServerParameters(command=sys.executable,args=[SERVER],env=env)
        def cli(*args):
            return subprocess.run([sys.executable,SERVER,*map(str,args)],env=env,
                                  capture_output=True,check=True).stdout

        async with stdio_client(params) as (r1,w1), stdio_client(params) as (r2,w2):
            async with ClientSession(r1,w1) as a, ClientSession(r2,w2) as b:
                await a.initialize()
                await b.initialize()
                async def draft(service, cost, ceiling):
                    res=await a.call_tool("draft_job",{"service":service,"title":"Fake fixture","prompt":"local only"})
                    self.assertFalse(res.is_error,res)
                    job=res.structured_content["id"]
                    self.assertFalse(json.loads(cli("pilot-prepare",job,"sim-testing",cost,ceiling))["may_generate"])
                    return job
                async def claim(s,job,client):
                    return await s.call_tool("pilot_claim",{"job_id":job,"client":client})
                async def status(s,job):
                    return (await s.call_tool("job_status",{"job_id":job})).structured_content
                async def attempt(s,job,token,cost=8,outputs=1):
                    return await s.call_tool("pilot_attempt",{"job_id":job,"claim_token":token,
                                        "simulated_screen_cost":cost,"simulated_outputs":outputs})

                job=await draft("flow_music",8,10)
                second=await draft("flow_music",4,10)
                video=await draft("flow",1,1)
                self.assertTrue((await a.call_tool("browser_handoff",{"job_id":job,"client":"codex"})).is_error)
                c1,c2=await asyncio.gather(claim(a,job,"codex"),claim(b,job,"claude_code"))
                self.assertEqual(sum(not item.is_error for item in (c1,c2)),1)
                token=(c2 if c1.is_error else c1).structured_content["claim_token"]
                self.assertNotIn("claim_token",(await status(b,job))["pilot"])
                self.assertTrue((await claim(b,second,"claude_code")).is_error)
                self.assertFalse((await claim(a,video,"codex")).is_error)
                self.assertTrue((await attempt(a,job,token,9)).is_error)
                self.assertTrue((await attempt(a,job,token,8,2)).is_error)

                # Expire only the pre-submit lease. Reclaim fences the old token.
                with closing(sqlite3.connect(path/"jobs.sqlite")) as con, con:
                    con.execute("UPDATE pilot_runs SET lease_until=0 WHERE job_id=?",(job,))
                fresh=(await claim(b,job,"claude_code")).structured_content["claim_token"]
                self.assertNotEqual(token,fresh)
                self.assertTrue((await attempt(a,job,token)).is_error)
                self.assertFalse((await attempt(b,job,fresh)).is_error)

            # Both MCP sessions end, as if both clients had disconnected.
        async with stdio_client(params) as (r,w):
            async with ClientSession(r,w) as c:
                await c.initialize()
                self.assertEqual((await status(c,job))["pilot"]["state"],"outcome_unknown")
                self.assertTrue((await attempt(c,job,fresh)).is_error)
                self.assertTrue((await claim(c,job,"antigravity_app")).is_error)
                async def observe(receipt):
                    return await c.call_tool("pilot_observe",{"job_id":job,"fake_receipt":receipt})
                self.assertTrue((await observe("https://example.com")).is_error)
                self.assertFalse((await observe("sim-music-demo")).is_error)
                self.assertFalse((await observe("sim-music-demo")).is_error)
                self.assertTrue((await observe("sim-other")).is_error)
                fixture=path/"sim.wav"
                with wave.open(str(fixture),"wb") as f:
                    f.setparams((1,2,8000,0,"NONE","not compressed"))
                    f.writeframes(bytes(1600))
                cli("import-result",job,fixture)
                got=await status(c,job)
                self.assertEqual(got["sha256"],hashlib.sha256(fixture.read_bytes()).hexdigest())
                self.assertEqual(got["pilot"]["state"],"verified")
                self.assertEqual(got["pilot"]["credits_spent"],0)
                self.assertEqual(got["pilot"]["external_calls"],0)
                over=await claim(c,second,"antigravity_app")
                self.assertTrue(over.is_error)
                self.assertIn("limit",str(over))

                # Simulate a future schema. Existing data stays present and the writer refuses it.
                with closing(sqlite3.connect(path/"jobs.sqlite")) as con, con:
                    con.execute("UPDATE pilot_schema SET version=99")
                invalid=await claim(c,second,"antigravity_app")
                self.assertTrue(invalid.is_error)
                self.assertIn("Unsupported pilot schema",str(invalid))
                with closing(sqlite3.connect(path/"jobs.sqlite")) as con:
                    self.assertEqual(con.execute("SELECT state FROM pilot_runs WHERE job_id=?",
                                                 (job,)).fetchone()[0],"verified")
