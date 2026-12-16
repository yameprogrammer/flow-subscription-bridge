"""Flow Music stdio contracts. Never calls or drives the provider."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
import wave

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

SERVER = str(Path(__file__).with_name("bridge.py"))
URL = "https://www.flowmusic.app/session"
SESSION = "1a111111-1111-4111-8111-111111111111"
OTHER = "2a222222-2222-4222-8222-222222222222"
CORE = {"draft_job", "job_status", "browser_handoff"}
MUSIC = {f"flow_music_{tool}" for tool in ("plan", "arm", "collect")}
IMAGE = {f"flow_image_{tool}" for tool in ("plan", "arm", "collect")}
QUOTE = "explicit_generation_total"


class LiveMusicTest(unittest.TestCase):
    def test_music_lifecycle(self):
        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(self.exercise(Path(directory)))

    def test_mode_isolation(self):
        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(self.modes(Path(directory)))

    def env(self, root, mode):
        return {
            **os.environ, "FLOW_BRIDGE_MODE": mode, "FLOW_BRIDGE_DIR": str(root / "state"),
            "FLOW_BRIDGE_ANTIGRAVITY_BRAIN": str(root / "brain"),
            "FLOW_BRIDGE_DOWNLOAD_DIR": str(root / "Downloads"), "PYTHONUTF8": "1",
        }

    def cli(self, env, *args):
        return subprocess.run([sys.executable, SERVER, *args], env=env,
                              capture_output=True, text=True)

    def wav(self, target):
        with wave.open(str(target), "wb") as f:
            f.setparams((1, 2, 8000, 0, "NONE", "PCM"))
            f.writeframes(bytes(1600))

    async def modes(self, root):
        for mode, expected in (("live-image",CORE|IMAGE),("live-media",CORE|IMAGE|MUSIC),
                               ("live-music",CORE|MUSIC),("core",CORE)):
            p = StdioServerParameters(command=sys.executable, args=[SERVER], env=self.env(root,mode))
            async with stdio_client(p) as (reader,writer), ClientSession(reader,writer) as client:
                await client.initialize()
                self.assertEqual({t.name for t in (await client.list_tools()).tools},expected)

    async def exercise(self, root):
        brain=root/"brain"
        downloads=brain/SESSION/"browser_sandbox"/"downloads"
        wrong_downloads=brain/OTHER/"browser_sandbox"/"downloads"
        fallback=root/"Downloads"
        for folder in (downloads,wrong_downloads,fallback):
            folder.mkdir(parents=True)
        self.wav(downloads/"old.wav")
        env=self.env(root,"live-music")
        p=StdioServerParameters(command=sys.executable,args=[SERVER],env=env)
        def args_for(job, **changes):
            return ({"job_id":job,"session_url":URL,"browser_session_id":SESSION,
                     "outputs":1,"credits":7,"quote_basis":QUOTE} | changes)

        async with stdio_client(p) as (r,w), ClientSession(r,w) as c:
            await c.initialize()

            async def draft(service="flow_music"):
                res=await c.call_tool("draft_job",{"service":service,"title":"Local WAV test","prompt":"Synthetic audio"})
                self.assertFalse(res.is_error,res)
                return res.structured_content["id"]

            job=await draft()
            image=await draft("flow")
            collision=await draft()
            expired=await draft()
            sim=await draft()
            fresh=await draft()
            self.assertNotEqual(self.cli(env,"authorize-flow-music",image,"--credits","7").returncode,0)
            self.assertNotEqual(self.cli(env,"authorize-flow-music",job,"--credits","-1").returncode,0)
            self.assertTrue((await c.call_tool("flow_music_plan",{"job_id":job})).is_error)
            fake=await c.call_tool("browser_handoff",{"job_id":job,"client":"antigravity_app"})
            self.assertFalse(fake.structured_content["limits"]["may_generate"])
            self.assertEqual(fake.structured_content["provider_url"],URL)
            self.assertEqual(self.cli(env,"pilot-prepare",sim,"sim-only","0","5").returncode,0)
            self.assertNotEqual(self.cli(env,"authorize-flow-music",sim,"--credits","7").returncode,0)

            for j in (job,collision,expired,fresh):
                auth=self.cli(env,"authorize-flow-music",j,"--credits","7")
                self.assertEqual(auth.returncode,0,auth.stderr)
                self.assertEqual(json.loads(auth.stdout)["credits"],7)
            with closing(sqlite3.connect(root/"state"/"jobs.sqlite")) as db, db:
                db.execute("UPDATE live_flow_music SET approval_expires=0 WHERE job_id=?",(expired,))
            self.assertNotEqual(self.cli(env,"pilot-prepare",job,"sim-back","0","5").returncode,0)
            self.assertNotEqual(self.cli(env,"authorize-flow-music",job,"--credits","8").returncode,0)
            self.assertTrue((await c.call_tool("flow_music_plan",{"job_id":expired})).is_error)
            self.assertTrue((await c.call_tool("flow_music_arm",args_for(expired))).is_error)
            plan=await c.call_tool("flow_music_plan",{"job_id":job})
            self.assertFalse(plan.is_error,plan)
            self.assertEqual(plan.structured_content["required_credits"],7)
            self.assertEqual(plan.structured_content["required_outputs"],1)
            self.assertEqual(plan.structured_content["required_quote_basis"],QUOTE)
            for bad in ({"credits":8},{"credits":0},{"credits":"7"},{"outputs":2},
                        {"quote_basis":"remaining_balance"},{"quote_basis":None},
                        {"session_url":"https://www.flowmusic.app.evil.test/session"},
                        {"session_url":URL+"?extra=1"},{"browser_session_id":"../other"}):
                out=await c.call_tool("flow_music_arm",args_for(job,**bad))
                self.assertTrue(out.is_error,bad)
            before=await c.call_tool("job_status",{"job_id":job})
            self.assertEqual(before.structured_content["live"]["state"],"approved_unsubmitted")
            armed=await c.call_tool("flow_music_arm",args_for(job))
            self.assertFalse(armed.is_error,armed)
            self.assertTrue(armed.structured_content["must_not_retry"])
            collision_result=await c.call_tool("flow_music_arm",args_for(collision))
            self.assertTrue(collision_result.is_error,collision_result)
            self.assertFalse((await c.call_tool("flow_music_arm",
                              args_for(fresh,browser_session_id=OTHER))).is_error)

        with closing(sqlite3.connect(root/"state"/"jobs.sqlite")) as db, db:
            db.execute("UPDATE live_flow_music SET approval_expires=0 WHERE job_id=?",(job,))
        async with stdio_client(p) as (r,w), ClientSession(r,w) as c:
            await c.initialize()
            async def collect(name, **changes):
                return await c.call_tool("flow_music_collect",{"job_id":job,"session_url":URL,
                                         "browser_session_id":SESSION,"download_name":name} | changes)

            unknown=await c.call_tool("job_status",{"job_id":job})
            self.assertEqual(unknown.structured_content["live"]["state"],"outcome_unknown")
            self.assertTrue(unknown.structured_content["live"]["must_not_retry"])
            self.assertTrue((await c.call_tool("flow_music_arm",args_for(job))).is_error)
            self.assertTrue((await c.call_tool("flow_music_plan",{"job_id":job})).is_error)
            self.wav(wrong_downloads/"wrong.wav")
            self.wav(fallback/"only_fallback.wav")
            self.assertTrue((await collect("wrong.wav",browser_session_id=OTHER)).is_error)
            self.assertTrue((await collect("only_fallback.wav")).is_error)
            for name in ("old.wav","../other.wav","C:/Media/result.wav","CON.wav","missing.wav"):
                self.assertTrue((await collect(name)).is_error,name)
            (downloads/"bad.wav").write_bytes(b"RIFF"+bytes(4)+b"WAVE")
            self.assertTrue((await collect("bad.wav")).is_error)
            self.wav(downloads/"linked_source.wav")
            try:
                os.link(downloads/"linked_source.wav",downloads/"hardlink.wav")
            except OSError:
                pass
            else:
                self.assertTrue((await collect("hardlink.wav")).is_error)
            actual=os.environ.get("FLOW_BRIDGE_EXISTING_WAV_FIXTURE")
            target=downloads/"original.wav"
            if actual:
                shutil.copyfile(actual,target)
            else:
                self.wav(target)
            self.assertTrue((await collect("original.wav",session_url=URL+"/")).is_error)
            accepted=await collect("original.wav")
            self.assertFalse(accepted.is_error,accepted)
            row=accepted.structured_content
            self.assertEqual(row["state"],"imported")
            self.assertEqual(row["filename"],"result.wav")
            self.assertEqual(row["sha256"],hashlib.sha256(target.read_bytes()).hexdigest())
            self.assertEqual(row["byte_count"],target.stat().st_size)
            self.assertEqual((root/"state"/row["relative_result"]).read_bytes(),target.read_bytes())
            self.assertFalse((fallback/"original.wav").exists())
            status=await c.call_tool("job_status",{"job_id":job})
            self.assertEqual(status.structured_content["live"],{"state":"imported","must_not_retry":True})
            self.assertTrue((await collect("original.wav")).is_error)


if __name__=="__main__":
    unittest.main()
