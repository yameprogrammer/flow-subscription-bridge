"""Print a user-scoped MCP installation plan; never modify a client config."""
import argparse
import json
import os
from pathlib import Path
import shlex
import sys

ROOT = Path(__file__).resolve().parents[1]
NAME = "flow_bridge"


def commands(client, python, root):
    bridge = str(root / "bridge.py")
    env = (f"FLOW_BRIDGE_DIR={root / 'local-state'}", "FLOW_BRIDGE_MODE=core")
    if client == "codex":
        return {
            "install": ["codex", "mcp", "add", NAME, "--env", env[0], "--env", env[1],
                        "--", str(python), bridge],
            "check": ["codex", "mcp", "get", NAME],
            "remove": ["codex", "mcp", "remove", NAME],
        }
    if client == "claude":
        return {
            "install": ["claude", "mcp", "add", "--transport", "stdio", "--scope", "user", NAME,
                        "--env", env[0], env[1], "--", str(python), bridge],
            "check": ["claude", "mcp", "get", NAME],
            "remove": ["claude", "mcp", "remove", "--scope", "user", NAME],
        }
    raise ValueError(f"Unknown client: {client}")


def shell_command(argv, kind):
    if kind == "powershell":
        return "& " + " ".join("'" + s.replace("'", "''") + "'" for s in argv)
    return shlex.join(argv)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("client", choices=("codex", "claude"))
    p.add_argument("--format", choices=("powershell", "posix", "json"),
                   default="powershell" if os.name == "nt" else "posix")
    args = p.parse_args()
    python = Path(os.path.abspath(sys.executable))
    if sys.prefix == sys.base_prefix:
        p.error("Run with the checkout's virtual environment Python after installing requirements.")
    plan = commands(args.client, python, ROOT)
    if args.format == "json":
        print(json.dumps(plan, ensure_ascii=True, indent=2))
        return
    print("# Check first. If an entry exists, inspect the scope and paths; do not overwrite it.")
    print(shell_command(plan["check"], args.format))
    print("# Only if the entry is absent:")
    print(shell_command(plan["install"], args.format))
    print("# To remove the exact user entry you added:")
    print(shell_command(plan["remove"], args.format))


if __name__ == "__main__":
    main()
