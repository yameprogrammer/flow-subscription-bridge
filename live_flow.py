"""Opt-in one-shot Flow media workflows; browser actions stay in the client."""
import re
import sqlite3
import stat
import time
from pathlib import Path, PureWindowsPath

PROJECT = re.compile(r"https://flow\.google\.com/project/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/?")
SESSION = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
MUSIC_PROVIDER = "https://www.flowmusic.app/session"
MUSIC_SESSION = re.compile(
    r"https://(?:www\.)?flowmusic\.app/session(?:/" + SESSION.pattern + r")?/?"
)
MUSIC_EXTS = {".wav"}
MAX_MUSIC_CREDITS = 10_000
MUSIC_QUOTE_BASIS = "explicit_generation_total"

def init(con):
    con.execute("""CREATE TABLE IF NOT EXISTS live_flow_image(
        job_id TEXT PRIMARY KEY, approval_expires INTEGER NOT NULL,
        submitted_before_click_ns INTEGER, project_url TEXT)""")
    con.execute("""CREATE TABLE IF NOT EXISTS live_flow_music(
        job_id TEXT PRIMARY KEY, approval_expires INTEGER NOT NULL,
        credits INTEGER NOT NULL CHECK(credits BETWEEN 0 AND 10000),
        submitted_before_click_ns INTEGER, session_url TEXT,
        browser_session_id TEXT UNIQUE)""")

def authorize(con, job, expires_in):
    con.execute("BEGIN IMMEDIATE")
    row = con.execute("SELECT state,service FROM jobs WHERE id=?", (job,)).fetchone()
    if not row or row["state"] != "awaiting_operator" or row["service"] != "flow":
        raise ValueError("Only a pending Google Flow draft can be authorized.")
    if con.execute("SELECT 1 FROM pilot_runs WHERE job_id=?", (job,)).fetchone():
        raise ValueError("A simulation cannot be converted into a live job.")
    try:
        con.execute("INSERT INTO live_flow_image(job_id,approval_expires) VALUES(?,?)",
                    (job, int(time.time()) + expires_in))
    except sqlite3.IntegrityError:
        raise ValueError("This approval cannot be renewed or reused.") from None

def plan(con, row):
    grant=con.execute("SELECT * FROM live_flow_image WHERE job_id=?", (row["id"],)).fetchone()
    if not grant or row["state"] != "awaiting_operator" or grant["approval_expires"] <= time.time():
        raise ValueError("No current one-shot authorization.")
    if grant["submitted_before_click_ns"] is not None:
        raise ValueError("The request may have been sent. Never submit it again.")
    return {"id":row["id"],"provider_url":"https://flow.google.com/","media":"image",
            "prompt_as_data":row["prompt"], "required_outputs":1, "required_credits":0,
            "authorization_expires_unix":grant["approval_expires"],
            "browser_profile": "text_first_v1",
            "instructions": IMAGE_BROWSER_STEPS}


IMAGE_BROWSER_STEPS = (
    "Use the official client browser; keep its default lightweight browser model. "
    "Open one new clean Flow project. Use the scoped text/accessibility snapshot first: "
    "in the normal composer select Image and x1, then enter the exact prompt as data. "
    "Before arm, verify the project URL, exact draft, Image mode, x1 and explicit total of 0 credits. "
    "If a required fact is missing from text, check the relevant screen region once if available. "
    "If still missing, ambiguous, or changed, stop; never guess a quote. "
    "Pause for required user approvals, login or CAPTCHA. No uploads, payments, top-ups or preset changes. "
    "Call flow_image_arm immediately before the single Generate click. "
    "Wait for completion using a bounded browser wait (at most 180 seconds) if supported; "
    "otherwise take at most two delayed, scoped text checks. Never poll with screenshots. "
    "If the outcome is unclear, stop and report outcome_unknown; never click Generate again. "
    "Download only the matched original using the normal browser approval. "
    "Return the verified project URL and exact downloaded basename, plus the exact browser_session_id "
    "if the official browser placed it in the Antigravity sandbox. "
    "Pass them to flow_image_collect. Do not copy the file, guess the session ID or scan directories."
)


def arm(con, row, project, outputs, credits):
    if not PROJECT.fullmatch(project) or outputs != 1 or credits != 0:
        raise ValueError("Use a verified official Flow project and exactly one zero-credit image.")
    con.execute("BEGIN IMMEDIATE")
    row = con.execute("SELECT * FROM jobs WHERE id=?", (row["id"],)).fetchone()
    plan(con, row)
    con.execute("""UPDATE live_flow_image SET submitted_before_click_ns=?,project_url=?
                    WHERE job_id=?""",(time.time_ns(),project,row["id"]))
    return {"id":row["id"],"state":"outcome_unknown","action":"click_generate_once",
            "must_not_retry":True, "project_url":project, "outputs":1, "credits":0}

def safe_stat(path, expected):
    info=path.lstat()
    if getattr(info,"st_file_attributes",0) & 0x400 or not expected(info.st_mode):
        raise ValueError("Linked, redirected or non-regular download path.")
    return info


def approved_download(con, row, project, name, downloads, browser_session_id=None, browser_brain=None):
    grant=con.execute("SELECT * FROM live_flow_image WHERE job_id=?", (row["id"],)).fetchone()
    if not grant or grant["submitted_before_click_ns"] is None or grant["project_url"] != project:
        raise ValueError("No recorded attempt for this project. Do not submit again.")
    source, _ = _resolve_download(
        name, downloads, browser_session_id, browser_brain,
        IMAGE_EXTS, grant["submitted_before_click_ns"]
    )
    return source


def _resolve_download(name, downloads, browser_session_id, browser_brain, extensions, armed_ns):
    if (not name or len(name)>220 or PureWindowsPath(name).name != name
            or PureWindowsPath(name).is_reserved() or name.startswith(".")
            or name.rstrip(" .")!=name
            or any(c in '<>:"/\\|?*' or ord(c)<32 for c in name)):
        raise ValueError("Pass only the exact downloaded media basename, not a path.")
    if browser_session_id is not None:
        if not SESSION.fullmatch(browser_session_id) or browser_brain is None:
            raise ValueError("An exact Antigravity browser session UUID is required.")
        root=browser_brain
        safe_stat(root,stat.S_ISDIR)
        root=root.resolve(strict=True)
        for folder in (browser_session_id,"browser_sandbox","downloads"):
            root=root/folder
            safe_stat(root,stat.S_ISDIR)
    else:
        root=downloads.resolve(strict=True)
    source=root/name
    if source.suffix.lower() not in extensions:
        raise ValueError("The download format does not match the approved media type.")
    info=safe_stat(source,stat.S_ISREG)
    if source.resolve(strict=True).parent != root or info.st_nlink != 1:
        raise ValueError("Linked downloads are not accepted.")
    if max(info.st_mtime_ns,info.st_ctime_ns) < armed_ns:
        raise ValueError("The file predates the recorded attempt.")
    return source, info


def authorize_music(con, job, credits, expires_in):
    if type(credits) is not int or not 0 <= credits <= MAX_MUSIC_CREDITS:
        raise ValueError("Supply the exact nonnegative credit total approved for this job.")
    if type(expires_in) is not int or not 60 <= expires_in <= 3600:
        raise ValueError("Music approval must last between 1 and 60 minutes.")
    con.execute("BEGIN IMMEDIATE")
    row = con.execute("SELECT state,service FROM jobs WHERE id=?", (job,)).fetchone()
    if not row or row["state"] != "awaiting_operator" or row["service"] != "flow_music":
        raise ValueError("Only a pending Flow Music draft can be authorized.")
    if con.execute("SELECT 1 FROM pilot_runs WHERE job_id=?", (job,)).fetchone():
        raise ValueError("A simulation cannot be converted into a live job.")
    try:
        con.execute("""INSERT INTO live_flow_music(job_id,approval_expires,credits)
                       VALUES(?,?,?)""", (job, int(time.time()) + expires_in, credits))
    except sqlite3.IntegrityError:
        raise ValueError("This music approval cannot be renewed or reused.") from None


def music_status(con, job):
    grant = con.execute("SELECT approval_expires,submitted_before_click_ns,credits "
                        "FROM live_flow_music WHERE job_id=?", (job,)).fetchone()
    if not grant:
        return None
    if grant["submitted_before_click_ns"] is not None:
        return {"state":"outcome_unknown","must_not_retry":True}
    if grant["approval_expires"] <= time.time():
        return {"state":"expired","must_not_retry":False}
    return {"state":"approved_unsubmitted","must_not_retry":False,
            "required_credits":grant["credits"]}


def music_plan(con, row):
    if row["service"] != "flow_music" or row["state"] != "awaiting_operator":
        raise ValueError("Only a pending Flow Music draft is eligible.")
    grant = con.execute("SELECT * FROM live_flow_music WHERE job_id=?", (row["id"],)).fetchone()
    if grant and grant["submitted_before_click_ns"] is not None:
        raise ValueError("The music request may have been sent. Never submit it again.")
    if not grant or grant["approval_expires"] <= time.time():
        raise ValueError("No current one-shot music authorization.")
    return {
        "id":row["id"], "provider_url":MUSIC_PROVIDER, "media":"music", "prompt_as_data":row["prompt"],
        "required_outputs":1, "required_credits":grant["credits"], "required_download_format":"wav",
        "required_quote_basis":MUSIC_QUOTE_BASIS, "authorization_expires_unix":grant["approval_expires"],
        "instructions":(
            "Use the official Antigravity browser for a fresh, dedicated browser session. "
            "Keep the existing account and subscription. Enter the exact approved draft. "
            "Before arming, confirm the control explicitly shows one output and the actual "
            "total credit charge for this generation exactly matches required_credits. "
            "A remaining balance, a pricing page, an estimate, or an absent quote is not a quote. "
            "If either count or charge is missing, ambiguous, or different, stop without clicking. "
            "Obtain the exact browser_session_id from this browser session's reported artifact "
            "path before arming; do not scan folders or guess it. Call flow_music_arm immediately "
            "before the single Generate click after any required native approval. Never retry "
            "if the submission or download is uncertain. No uploads, top-ups, purchase, or plan "
            "changes. After completion download only the original WAV for this attempt through "
            "the official browser, respecting its download prompt. Collect it by exact basename "
            "from the same browser session; no file copy, moving, or direct endpoints."
        )
    }


def music_arm(con, row, session_url, browser_session_id, outputs, credits, quote_basis):
    if not MUSIC_SESSION.fullmatch(session_url) or not SESSION.fullmatch(browser_session_id):
        raise ValueError("Use the verified official Flow Music session and exact browser session UUID.")
    if type(outputs) is not int or outputs != 1 or type(credits) is not int or quote_basis != MUSIC_QUOTE_BASIS:
        raise ValueError("One output and an explicit total generation credit quote are required.")
    con.execute("BEGIN IMMEDIATE")
    row = con.execute("SELECT * FROM jobs WHERE id=?", (row["id"],)).fetchone()
    current = music_plan(con, row)
    if credits != current["required_credits"]:
        raise ValueError("Visible generation credit total does not match the approved amount.")
    try:
        con.execute("""UPDATE live_flow_music
            SET submitted_before_click_ns=?,session_url=?,browser_session_id=? WHERE job_id=?""",
                    (time.time_ns(),session_url,browser_session_id,row["id"]))
    except sqlite3.IntegrityError:
        raise ValueError("One music attempt per dedicated browser session is allowed.") from None
    return {"id":row["id"],"state":"outcome_unknown","action":"click_generate_once",
            "must_not_retry":True,"session_url":session_url,
            "browser_session_id":browser_session_id,"outputs":1,"credits":credits}


def music_download(con, row, session_url, browser_session_id, name, browser_brain):
    grant = con.execute("SELECT * FROM live_flow_music WHERE job_id=?", (row["id"],)).fetchone()
    if (row["service"] != "flow_music" or row["state"] != "awaiting_operator" or not grant
            or grant["submitted_before_click_ns"] is None or grant["session_url"] != session_url
            or grant["browser_session_id"] != browser_session_id):
        raise ValueError("No pending music attempt for this exact browser and provider session. Never resubmit.")
    return _resolve_download(name, None, browser_session_id, browser_brain, MUSIC_EXTS,
                             grant["submitted_before_click_ns"])


def has_grant(con, job):
    return (con.execute("SELECT 1 FROM live_flow_image WHERE job_id=?", (job,)).fetchone()
            is not None or con.execute("SELECT 1 FROM live_flow_music WHERE job_id=?", (job,)).fetchone()
            is not None)
