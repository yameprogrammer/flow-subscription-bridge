"""Zero-spend coordination pilot. No credentials, provider calls or browser control."""
import hashlib
import sqlite3
import time
from uuid import uuid4

LEASE_SECONDS = 90
BUSY = ("claimed", "outcome_unknown", "observed")
MAX_CREDITS = 100_000


PILOT_SCHEMA = 1


def init(con):
    con.execute("""CREATE TABLE IF NOT EXISTS pilot_schema(
        singleton INTEGER PRIMARY KEY CHECK(singleton=1), version INTEGER NOT NULL)""")
    version = con.execute("SELECT version FROM pilot_schema WHERE singleton=1").fetchone()
    if version is None:
        with con:
            con.execute("INSERT OR IGNORE INTO pilot_schema VALUES(1,?)", (PILOT_SCHEMA,))
        version = con.execute("SELECT version FROM pilot_schema WHERE singleton=1").fetchone()
    if version[0] != PILOT_SCHEMA:
        raise ValueError("Unsupported pilot schema. Use a compatible version; do not recreate the database.")
    con.execute("""CREATE TABLE IF NOT EXISTS pilot_pools(
        service TEXT NOT NULL, profile TEXT NOT NULL, credit_limit INTEGER NOT NULL,
        PRIMARY KEY(service, profile))""")
    con.execute("""CREATE TABLE IF NOT EXISTS pilot_runs(
        job_id TEXT PRIMARY KEY, service TEXT NOT NULL, profile TEXT NOT NULL,
        cost INTEGER NOT NULL, mode TEXT NOT NULL DEFAULT 'simulation',
        state TEXT NOT NULL DEFAULT 'queued', worker TEXT, lease_until INTEGER,
        token_hash TEXT, receipt TEXT, updated_at INTEGER NOT NULL,
        UNIQUE(service, profile, receipt))""")


def data(row):
    return {k: row[k] for k in ("job_id", "service", "profile", "cost", "mode",
                                "state", "worker", "lease_until", "receipt", "updated_at")} | {
           "outputs": 1, "external_calls": 0, "credits_spent": 0, "may_generate": False}


def row_for(con, job):
    row = con.execute("SELECT * FROM pilot_runs WHERE job_id=?", (job,)).fetchone()
    if not row:
        raise ValueError("Not a simulation job. Prepare it locally first.")
    return row


def now():
    return int(time.time())


def digest(token):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def prepare(con, job_id, service, profile, cost, ceiling):
    if not (0 <= cost <= ceiling <= MAX_CREDITS):
        raise ValueError("Simulated cost must fit the simulated pool.")
    con.execute("BEGIN IMMEDIATE")
    original = con.execute("SELECT state, service FROM jobs WHERE id=?", (job_id,)).fetchone()
    if not original or original["state"] != "awaiting_operator" or original["service"] != service:
        raise ValueError("Only a pending draft can enter the simulation.")
    con.execute("INSERT OR IGNORE INTO pilot_pools VALUES(?,?,?)", (service, profile, ceiling))
    known = con.execute("SELECT credit_limit FROM pilot_pools WHERE service=? AND profile=?",
                        (service, profile)).fetchone()[0]
    if known != ceiling:
        raise ValueError("This simulation pool already has a different limit.")
    try:
        con.execute("""INSERT INTO pilot_runs(job_id,service,profile,cost,updated_at)
                       VALUES(?,?,?,?,?)""", (job_id, service, profile, cost, now()))
    except sqlite3.IntegrityError:
        raise ValueError("This job is already in the simulation.")
    return data(row_for(con, job_id))


def claim(con, job, worker):
    con.execute("BEGIN IMMEDIATE")
    row = row_for(con, job)
    stamp = now()
    if row["state"] not in ("queued", "claimed"):
        raise ValueError("Do not resubmit. Recover or read the existing outcome.")
    if row["state"] == "claimed" and row["lease_until"] > stamp:
        raise ValueError("Another claim is active.")
    # Only an unsubmitted, expired lease can be returned to the queue.
    con.execute("""UPDATE pilot_runs SET state='queued', worker=NULL, lease_until=NULL,
                   token_hash=NULL, updated_at=? WHERE service=? AND profile=?
                   AND state='claimed' AND lease_until<=?""",
                (stamp, row["service"], row["profile"], stamp))
    reserved, active = con.execute("""SELECT COALESCE(SUM(cost),0),
                    COALESCE(SUM(CASE WHEN state IN ('claimed','outcome_unknown','observed') THEN 1 ELSE 0 END),0)
               FROM pilot_runs WHERE service=? AND profile=? AND state IN
                    ('claimed','outcome_unknown','observed','verified')""",
               (row["service"], row["profile"])).fetchone()
    ceiling = con.execute("SELECT credit_limit FROM pilot_pools WHERE service=? AND profile=?",
                          (row["service"], row["profile"])).fetchone()[0]
    if active:
        raise ValueError("This simulation pool already has an active or uncertain job.")
    if reserved + row["cost"] > ceiling:
        raise ValueError("Simulation pool limit exceeded.")
    token = uuid4().hex
    con.execute("""UPDATE pilot_runs SET state='claimed', worker=?, lease_until=?,
                   token_hash=?, updated_at=? WHERE job_id=?""",
                (worker, stamp + LEASE_SECONDS, digest(token), stamp, job))
    return data(row_for(con, job)) | {"claim_token": token}


def attempt(con, job, token, screen_cost, outputs):
    con.execute("BEGIN IMMEDIATE")
    row = row_for(con, job)
    stamp = now()
    if row["state"] != "claimed" or row["lease_until"] <= stamp or row["token_hash"] != digest(token):
        raise ValueError("No valid unsubmitted lease. Do not retry a recorded attempt.")
    if outputs != 1 or screen_cost != row["cost"]:
        raise ValueError("Simulated screen quote does not match the prepared job.")
    con.execute("""UPDATE pilot_runs SET state='outcome_unknown', lease_until=NULL,
                   token_hash=NULL, updated_at=? WHERE job_id=?""", (stamp, job))
    return data(row_for(con, job))


def observe(con, job, receipt):
    con.execute("BEGIN IMMEDIATE")
    row = row_for(con, job)
    if row["state"] in ("observed","verified") and row["receipt"] == receipt:
        return data(row)
    if row["state"] != "outcome_unknown":
        raise ValueError("No uncertain simulation attempt to reconcile.")
    try:
        con.execute("UPDATE pilot_runs SET state='observed', receipt=?, updated_at=? WHERE job_id=?",
                    (receipt, now(), job))
    except sqlite3.IntegrityError:
        raise ValueError("That simulated receipt is already assigned to another job.")
    return data(row_for(con, job))
