"""Local job bridge for subscription web tools; no browser automation/network."""
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import wave
from typing import Literal, Annotated, Any
from uuid import uuid4

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

import pilot
import live_flow

ROOT = Path(os.environ.get("FLOW_BRIDGE_DIR", Path(__file__).with_name("local-state"))).resolve()
PROVIDERS = {
    "flow": ("https://flow.google.com/", {".mp4", ".webm", ".png", ".jpg", ".jpeg", ".webp"}),
    "flow_music": (live_flow.MUSIC_PROVIDER, {".mp3", ".wav", ".flac", ".m4a"}),
}
ID = re.compile(r"[0-9a-f]{32}")
MAX_BYTES = 512 * 1024 * 1024
mcp = MCPServer(
    "flow-subscription-bridge", version="0.3.0rc1",
    instructions="Draft local creative jobs and retrieve state. No web browsing, service login or credit spending."
)

@contextlib.contextmanager
def db():
    ROOT.mkdir(exist_ok=True, parents=True)
    con = sqlite3.connect(ROOT / "jobs.sqlite", timeout=5)
    con.row_factory = sqlite3.Row
    try:
        with con:
            con.execute("""CREATE TABLE IF NOT EXISTS jobs(
                id TEXT PRIMARY KEY, service TEXT NOT NULL, title TEXT NOT NULL,
                prompt TEXT NOT NULL, state TEXT NOT NULL,
                filename TEXT, byte_count INTEGER, sha256 TEXT)""")
            pilot.init(con)
            live_flow.init(con)
            yield con
    finally:
        con.close()

def lookup(con, job_id):
    if not ID.fullmatch(job_id):
        raise ValueError("Invalid job ID.")
    row = con.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    if row is None:
        raise ValueError("Unknown job ID.")
    return row

def public(row):
    out = {k: row[k] for k in ("id","service","title","state","filename","byte_count","sha256")}
    out["relative_result"] = "results/" + row["id"] + "/" + row["filename"] if row["filename"] else None
    return out

@mcp.tool()
def draft_job(
    service: Literal["flow", "flow_music"],
    title: Annotated[str, Field(min_length=1,max_length=100)],
    prompt: Annotated[str, Field(min_length=1,max_length=9000)],
) -> dict[str, Any]:
    """Save a local draft only. The operator opens the official service and runs generation."""
    title, prompt = title.strip(), prompt.strip()
    if not title or not prompt or "\x00" in title + prompt:
        raise ValueError("Title and prompt must contain text.")
    job_id=uuid4().hex
    with db() as con:
        con.execute("INSERT INTO jobs(id,service,title,prompt,state) VALUES(?,?,?,?,?)",
                    (job_id,service,title,prompt,"awaiting_operator"))
    return {"id":job_id,"state":"awaiting_operator","provider_url":PROVIDERS[service][0],
            "external_calls":0,"credits_spent":0}

@mcp.tool()
def job_status(job_id: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]) -> dict[str, Any]:
    """Read a specific local job. The server does not know the provider's generation status."""
    with db() as con:
        row=lookup(con,job_id)
        result = public(row)
        run = con.execute("SELECT * FROM pilot_runs WHERE job_id=?", (job_id,)).fetchone()
        if run:
            result["pilot"] = pilot.data(run)
        if row["service"] == "flow_music":
            live = live_flow.music_status(con,job_id)
            if live:
                result["live"] = ({"state":"imported","must_not_retry":True}
                                  if row["state"] == "imported" else live)
        return result

CLIENTS = {
    "codex": "Use Desktop Browser. Prefer the officially connected Chrome when it is already signed in; otherwise use the built-in browser and let the user sign in.",
    "claude_code": "Use the official Claude in Chrome integration on the connected Chrome profile. Hand authentication prompts back to the user.",
    "antigravity_app": "Use the built-in browser on a supported personal-account app. The operator signs in to that browser profile directly.",
    "antigravity_ide": "Use the official /browser connection to local Chrome. Do not modify browser security settings from the bridge.",
}

@mcp.tool()
def browser_handoff(
    job_id: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")],
    client: Literal["codex", "claude_code", "antigravity_app", "antigravity_ide"],
) -> dict[str, Any]:
    """Return a prepared task to the calling agent's official browser tool. This does not invoke it."""
    with db() as con:
        row = lookup(con, job_id)
        if row["state"] != "awaiting_operator":
            raise ValueError("Do not resubmit a job with an imported result.")
        if con.execute("SELECT 1 FROM pilot_runs WHERE job_id=?", (job_id,)).fetchone():
            raise ToolError("Simulation job: no browser handoff.")
        service = row["service"]
        return {
            "id": job_id, "provider_url": PROVIDERS[service][0],
            "provider_hosts": ["flow.google.com"] if service == "flow" else
                ["flowmusic.app", "www.flowmusic.app"],
            "client_route": CLIENTS[client],
            "prompt_as_data": row["prompt"],
            "execution_mode": "preview_only",
            "external_calls": 0,
            "limits": {"may_generate": False, "may_upload": False, "may_pay": False},
            "stops": ["authentication", "unexpected origin or account", "generation requires separate authorization",
                       "captcha", "site permission prompt", "download approval"],
        }

def pilot_tool():
    if os.environ.get("FLOW_BRIDGE_MODE") in ("core","live-image","live-music","live-media"):
        return lambda fn: fn
    return mcp.tool()


JobId = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
Client = Literal["codex", "claude_code", "antigravity_app", "antigravity_ide"]

@contextlib.contextmanager
def pilot_tool_db():
    try:
        with db() as con:
            yield con
    except ValueError as exc:
        raise ToolError(str(exc)) from None
    except sqlite3.OperationalError as exc:
        if getattr(exc, "sqlite_errorcode", None) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise ToolError("Local store busy. Read job status before any further action.") from None
        raise

@pilot_tool()
def pilot_claim(job_id: JobId, client: Client) -> dict[str, Any]:
    """Claim a locally prepared simulation job. No actual browser or account access."""
    with pilot_tool_db() as con:
        return pilot.claim(con, job_id, client)

@pilot_tool()
def pilot_attempt(
    job_id: JobId, claim_token: JobId,
    simulated_screen_cost: Annotated[int, Field(ge=0,le=pilot.MAX_CREDITS)],
    simulated_outputs: Annotated[int, Field(ge=1,le=20)],
) -> dict[str, Any]:
    """Persist a fake submission attempt. Never click Generate based on this tool."""
    with pilot_tool_db() as con:
        return pilot.attempt(con, job_id, claim_token, simulated_screen_cost, simulated_outputs)

@pilot_tool()
def pilot_observe(
    job_id: JobId, fake_receipt: Annotated[str, Field(pattern=r"^sim-[a-z0-9-]{1,60}$")],
) -> dict[str, Any]:
    """Reconcile a fake receipt in the simulation. Never pass a real service URL or identifier."""
    with pilot_tool_db() as con:
        return pilot.observe(con, job_id, fake_receipt)

def live_tool(kind="image"):
    if os.environ.get("FLOW_BRIDGE_MODE") not in ("live-"+kind,"live-media"):
        return lambda fn: fn
    return mcp.tool()


@live_tool()
def flow_image_plan(job_id: JobId) -> dict[str, Any]:
    """Read a locally approved, one-shot, zero-credit Google Flow image job."""
    with pilot_tool_db() as con:
        return live_flow.plan(con,lookup(con,job_id))


@live_tool()
def flow_image_arm(
    job_id: JobId, project_url: Annotated[str, Field(max_length=130)],
    outputs: Annotated[int, Field(ge=1,le=20)], credits: Annotated[int, Field(ge=0,le=10000)],
) -> dict[str, Any]:
    """Before Generate, attest the visible quote and persist a single attempt. Never retry."""
    with pilot_tool_db() as con:
        return live_flow.arm(con,lookup(con,job_id),project_url,outputs,credits)


@live_tool()
def flow_image_collect(
    job_id: JobId, project_url: Annotated[str, Field(max_length=130)],
    download_name: Annotated[str, Field(min_length=1,max_length=220)],
    browser_session_id: Annotated[str, Field(min_length=36,max_length=36)] | None = None,
) -> dict[str, Any]:
    """Collect approved original: basename plus exact Antigravity browser session UUID when applicable. Never pass an absolute path."""
    try:
        with pilot_tool_db() as con:
            row=lookup(con,job_id)
            if row["state"]=="imported":
                raise ToolError("A file is already attached. Read job_status.")
            source=live_flow.approved_download(con,row,project_url,download_name,
                       Path(os.environ.get("FLOW_BRIDGE_DOWNLOAD_DIR",Path.home()/"Downloads")),
                       browser_session_id,
                       Path(os.environ.get("FLOW_BRIDGE_ANTIGRAVITY_BRAIN",
                                           Path.home()/".gemini/antigravity/brain")))
        return import_file(job_id,source)
    except (FileNotFoundError,ValueError):
        raise ToolError("The verified download is missing or invalid. Do not generate again.") from None


BrowserSessionId = Annotated[str, Field(pattern=r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$")]
MusicSessionUrl = Annotated[str, Field(min_length=1,max_length=130)]
MusicCredits = Annotated[int, Field(strict=True,ge=0,le=live_flow.MAX_MUSIC_CREDITS)]


@live_tool("music")
def flow_music_plan(job_id: JobId) -> dict[str, Any]:
    """Read the locally approved Flow Music one-shot plan and exact total credit quote."""
    with pilot_tool_db() as con:
        return live_flow.music_plan(con,lookup(con,job_id))


@live_tool("music")
def flow_music_arm(
    job_id: JobId, session_url: MusicSessionUrl, browser_session_id: BrowserSessionId,
    outputs: Annotated[int, Field(strict=True,ge=1,le=20)], credits: MusicCredits,
    quote_basis: Literal["explicit_generation_total"],
) -> dict[str, Any]:
    """Attest one output and the explicit total generation charge before the only click. A balance or estimate doesn't qualify."""
    with pilot_tool_db() as con:
        return live_flow.music_arm(con,lookup(con,job_id),session_url,browser_session_id,
                                   outputs,credits,quote_basis)


@live_tool("music")
def flow_music_collect(
    job_id: JobId, session_url: MusicSessionUrl, browser_session_id: BrowserSessionId,
    download_name: Annotated[str, Field(min_length=1,max_length=220)],
) -> dict[str, Any]:
    """Import the original WAV by exact basename from the Antigravity browser session bound before the click."""
    try:
        with pilot_tool_db() as con:
            source,info=live_flow.music_download(
                con,lookup(con,job_id),session_url,browser_session_id,download_name,
                Path(os.environ.get("FLOW_BRIDGE_ANTIGRAVITY_BRAIN",Path.home()/".gemini/antigravity/brain"))
            )
        return import_file(job_id,source,expected_source=info)
    except (OSError,ValueError):
        raise ToolError("The verified WAV is missing or invalid. Do not generate again.") from None


def complete_pcm_wav(path):
    """Verify conventional RIFF PCM complete frames; no codecs, tools, or decoding subprocess."""
    try:
        with path.open("rb") as raw:
            header=raw.read(12)
            if header[:4]!=b"RIFF" or int.from_bytes(header[4:8],"little")+8!=path.stat().st_size:
                return False
            raw.seek(0)
            with wave.open(raw,"rb") as w:
                remaining=w.getnframes()
                if not remaining or not w.getframerate():
                    return False
                frame_size=w.getnchannels()*w.getsampwidth()
                while remaining:
                    n=min(remaining,4096)
                    if len(w.readframes(n))!=n*frame_size:
                        return False
                    remaining-=n
                return True
    except (OSError,EOFError,ValueError,wave.Error):
        return False


def file_signature(info):
    return (info.st_dev,info.st_ino,info.st_mode,info.st_nlink,info.st_size,
            info.st_mtime_ns,info.st_ctime_ns)


def recognized(path, ext):
    with path.open("rb") as f:
        h=f.read(32)
    checks={
        ".png":lambda: h.startswith(b"\x89PNG\r\n\x1a\n") and h[12:16] == b"IHDR",
        ".jpg":lambda: h.startswith(b"\xff\xd8\xff"),
        ".jpeg":lambda: h.startswith(b"\xff\xd8\xff"),
        ".webp":lambda: h.startswith(b"RIFF") and h[8:12] == b"WEBP",
        ".mp4":lambda: h[4:8]==b"ftyp", ".m4a":lambda: h[4:8]==b"ftyp",
        ".webm":lambda: h[:4]==b"\x1aE\xdf\xa3", ".flac":lambda: h[:4]==b"fLaC",
        ".wav":lambda: h[:4] in (b"RIFF",b"RF64") and h[8:12]==b"WAVE",
        ".mp3":lambda: h[:3]==b"ID3" or (len(h)>=2 and h[0]==255 and h[1]&224==224),
    }
    return checks[ext]()

def import_file(job_id, source, *, expected_source=None):
    with db() as con:
        con.execute("BEGIN IMMEDIATE")
        row=lookup(con,job_id)
        if row["state"] != "awaiting_operator":
            raise ValueError("This job already has a result.")
        run = con.execute("SELECT * FROM pilot_runs WHERE job_id=?", (job_id,)).fetchone()
        if run and run["state"] != "observed":
            raise ValueError("Resolve the simulated result before importing the fixture.")
        ext=source.suffix.lower()
        if not source.is_file() or ext not in PROVIDERS[row["service"]][1]:
            raise ValueError("Choose a local media file for this service.")
        size=source.stat().st_size
        if not 0 < size <= MAX_BYTES:
            raise ValueError("The selected file exceeds the size limit or is empty.")
        out_dir=ROOT/"results"/job_id
        out_dir.mkdir(parents=True,exist_ok=True)
        tmp=out_dir/(uuid4().hex+".tmp")
        out=out_dir/("result"+ext)
        n=0
        digest=hashlib.sha256()
        try:
            with source.open("rb") as r,tmp.open("xb") as w:
                if expected_source and file_signature(os.fstat(r.fileno()))!=file_signature(expected_source):
                    raise ValueError("The browser download changed before collection.")
                for block in iter(lambda:r.read(1024*1024),b""):
                    n+=len(block)
                    if n>MAX_BYTES: raise ValueError("File exceeds limit.")
                    w.write(block)
                    digest.update(block)
                if expected_source and file_signature(os.fstat(r.fileno()))!=file_signature(expected_source):
                    raise ValueError("The browser download changed during collection.")
            if n != size or not recognized(tmp,ext) or (expected_source and not complete_pcm_wav(tmp)):
                raise ValueError("Invalid or changing media file.")
            if out.exists():
                raise ValueError("Result already exists; preserving it.")
            tmp.replace(out)
            con.execute("UPDATE jobs SET state=?,filename=?,byte_count=?,sha256=? WHERE id=?",
                        ("imported",out.name,n,digest.hexdigest(),job_id))
        finally:
            tmp.unlink(missing_ok=True)
        if run:
            con.execute("UPDATE pilot_runs SET state='verified', updated_at=? WHERE job_id=?",
                        (pilot.now(), job_id))
        return public(lookup(con,job_id))

def main():
    if len(sys.argv)==1:
        mcp.run("stdio")
        return
    p=argparse.ArgumentParser(description="Local operator only; never called by an MCP tool.")
    sub=p.add_subparsers(dest="action",required=True)
    sub.add_parser("show").add_argument("job_id")
    imp=sub.add_parser("import-result")
    imp.add_argument("job_id")
    imp.add_argument("source",type=Path)
    prep=sub.add_parser("pilot-prepare")
    prep.add_argument("job_id")
    prep.add_argument("profile", help="A dummy alias, never a login or email.")
    prep.add_argument("cost", type=int)
    prep.add_argument("ceiling", type=int)
    allow=sub.add_parser("authorize-flow-image")
    allow.add_argument("job_id")
    allow.add_argument("--minutes", type=int, default=15, choices=range(1,61), metavar="1-60")
    music=sub.add_parser("authorize-flow-music")
    music.add_argument("job_id")
    music.add_argument("--credits", type=int, required=True,
                       help="Exact visibly quoted total credits for the one output; not the account balance.")
    music.add_argument("--minutes", type=int, default=15, choices=range(1,61), metavar="1-60")
    args=p.parse_args()
    if args.action=="show":
        with db() as con:
            row=lookup(con,args.job_id)
            data={**public(row),"provider_url":PROVIDERS[row["service"]][0],"prompt":row["prompt"]}
    elif args.action=="pilot-prepare":
        if not re.fullmatch(r"sim-[a-z0-9-]{1,36}", args.profile):
            p.error("Use a dummy alias beginning with sim-.")
        with db() as con:
            row=lookup(con,args.job_id)
            if row["state"] != "awaiting_operator":
                p.error("Only pending drafts can be used in the simulation.")
            data=pilot.prepare(con,args.job_id,row["service"],args.profile,args.cost,args.ceiling)
            if live_flow.has_grant(con,args.job_id):
                p.error("A live-authorized job cannot enter the simulation.")
    elif args.action=="authorize-flow-image":
        with db() as con:
            live_flow.authorize(con,args.job_id,args.minutes*60)
        data={"id":args.job_id,"authorization":"one_zero_credit_flow_image","minutes":args.minutes}
    elif args.action=="authorize-flow-music":
        with db() as con:
            live_flow.authorize_music(con,args.job_id,args.credits,args.minutes*60)
        data={"id":args.job_id,"authorization":"one_flow_music","outputs":1,
              "credits":args.credits,"minutes":args.minutes}
    else:
        data=import_file(args.job_id,args.source)
    print(json.dumps(data,ensure_ascii=False,indent=2))

if __name__=="__main__":
    main()
