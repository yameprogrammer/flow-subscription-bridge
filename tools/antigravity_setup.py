"""Register this checkout in Antigravity's user-level MCP configuration."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import uuid

NAME = "flow_bridge"
TOOLS = ("draft_job", "job_status", "browser_handoff")
ROOT = Path(__file__).resolve().parents[1]


LIVE_TOOLS = ("flow_image_plan", "flow_image_arm", "flow_image_collect")
MUSIC_TOOLS = ("flow_music_plan", "flow_music_arm", "flow_music_collect")
MODES = {"core": (), "live-image": LIVE_TOOLS, "live-music": MUSIC_TOOLS,
         "live-media": LIVE_TOOLS + MUSIC_TOOLS}


def desired(python, root, mode="core"):
    tools = TOOLS + MODES[mode]
    return dict(command=str(python), args=[str(root / "bridge.py")], cwd=str(root),
                disabled=False,
                env={"PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1",
                     "FLOW_BRIDGE_DIR": str(root / "local-state"), "FLOW_BRIDGE_MODE": mode},
                enabledTools=list(tools), tools={t: {"eager": True} for t in tools})


def unique_pairs(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError("Duplicate config key; no changes made.")
        result[k] = v
    return result


def invalid_constant(_):
    raise ValueError("Nonstandard JSON numeric value; no changes made.")


def parse(raw):
    result = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_pairs, parse_constant=invalid_constant) if raw is not None else {}
    if not isinstance(result, dict) or not isinstance(result.get("mcpServers", {}), dict):
        raise ValueError("Expected an Antigravity JSON object containing an mcpServers map.")
    return result


def current(path):
    if path.is_symlink():
        raise ValueError("Refusing a symbolic link as the config file.")
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def change(path, entry, action):
    if action == "check":
        actual = parse(current(path)).get("mcpServers", {}).get(NAME)
        return "registered" if actual == entry else ("missing" if actual is None else "different")
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_name(path.name + ".flow-bridge.lock")
    with lock.open("x", encoding="utf-8"):
        pass
    temp = None
    marker = path.with_name(path.name + ".flow-bridge-owner.json")
    try:
        old = current(path)
        cfg = parse(old)
        servers = cfg.setdefault("mcpServers", {})
        if NAME in servers and servers[NAME] != entry:
            raise ValueError("A different flow_bridge entry exists; refusing to overwrite or remove it.")
        if action == "install" and NAME in servers:
            if marker.is_file() and not marker.is_symlink() and json.loads(marker.read_text(encoding="utf-8")) == entry:
                return "already_registered"
            raise ValueError("Matching entry lacks this installer's ownership record; left unchanged.")
        if action == "remove" and NAME in servers:
            if not marker.is_file() or marker.is_symlink() or json.loads(marker.read_text(encoding="utf-8")) != entry:
                raise ValueError("Ownership not established; left unchanged.")
        if action == "install" and (marker.exists() or marker.is_symlink()):
            raise ValueError("A prior ownership record exists. Inspect before reinstalling.")
        if action == "remove" and NAME not in servers:
            return "already_absent"
        if action == "install":
            servers[NAME] = entry
        else:
            del servers[NAME]
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".flow-bridge-", delete=False) as f:
            temp = Path(f.name)
            f.write((json.dumps(cfg, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        if old is not None:
            backup = path.with_name(path.name + ".flow-bridge-backup-" + uuid.uuid4().hex)
            with backup.open("xb") as f:
                f.write(old)
                f.flush()
                os.fsync(f.fileno())
        if current(path) != old:
            raise ValueError("Antigravity configuration changed while saving. Check it and retry.")
        os.replace(temp, path)
        if action == "install":
            with marker.open("x", encoding="utf-8") as f:
                json.dump(entry, f)
        else:
            marker.unlink()
        return "registered" if action == "install" else "removed"
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
        lock.unlink(missing_ok=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["check", "install", "remove"])
    modes = p.add_mutually_exclusive_group()
    modes.add_argument("--mode", choices=tuple(MODES), default="core")
    modes.add_argument("--live-image", action="store_const", dest="mode", const="live-image",
                       help="Compatibility alias for --mode live-image.")
    args = p.parse_args()
    config = Path.home() / ".gemini" / "config" / "mcp_config.json"
    # Do not resolve the venv executable symlink, which would bypass the venv on Unix.
    python = Path(os.path.abspath(sys.executable))
    if not python.is_file() or not (ROOT / "bridge.py").is_file():
        p.error("Run with the local project venv Python after installing requirements.")
    if args.action == "install":
        try:
            import mcp.server.mcpserver  # noqa: F401
        except ImportError:
            p.error("Run with the project venv Python after installing requirements.")
    try:
        state = change(config, desired(python, ROOT, args.mode), args.action)
    except (OSError, ValueError) as exc:
        p.exit(2, f"Flow Bridge registration failed: {exc}\n")
    print(state)
    if args.action == "check" and state != "registered":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
