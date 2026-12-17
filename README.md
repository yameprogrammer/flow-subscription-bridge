# Flow Subscription Bridge

An unofficial local MCP server for handing creative jobs across Codex, Claude Code, and Antigravity. It prepares jobs for people who already use Google Flow or Flow Music in their browser. It is not affiliated with Google and does not call a Google generation API.

**v0.2 is a local prototype.** The server returns a browser handoff with a prompt and an official service link. It does not open browsers, sign in, submit prompts, upload files, download media, or spend credits. The simulation exercises multi-agent coordination with local fixtures only.

**Choosing a version:** This branch is the v0.2 local preview. For the newer client setup helpers or opt-in media workflows, see the [v0.3.0-rc.1 release candidate](../../releases/tag/v0.3.0-rc.1). Its live image and experimental live music modes are not available in v0.2.

## Quick start

Requires Python 3.11 or newer. Windows with Python 3.11 is tested.

```text
python -m venv .venv
# Activate .venv for your shell before the next commands.
python -m pip install -r requirements.txt
python -m unittest -v
```

Activate the virtual environment before installing or testing, or use its Python executable directly (`.venv/Scripts/python.exe` on Windows, `.venv/bin/python` on macOS/Linux).

### Connect an MCP client

Use your virtual environment's absolute Python path and the absolute path to `bridge.py`. The examples use placeholders; replace them before running.

```text
codex mcp add flow-bridge -- "<venv-python>" "<repo>/bridge.py"
claude mcp add --transport stdio flow-bridge -- "<venv-python>" "<repo>/bridge.py"
```

For Antigravity, add the following entry using the client’s MCP configuration:

```json
{"mcpServers":{"flow-bridge":{"command":"<venv-python>","args":["<repo>/bridge.py"]}}}
```

Start with `draft_job` and `browser_handoff`. The browser and account remain under the user’s control. If the user produces media separately, the local operator can run `python bridge.py import-result JOB_ID PATH` to register it, then use `job_status` to check the recorded hash. The bridge is not an authentication or permission boundary between clients on the same computer. Only connect trusted local clients. Don’t expose this service to the internet.

## Verify the connection without spending credits

1. From any project other than the bridge checkout, ask your agent to use only the Flow Bridge MCP tools to create a draft with service `flow`, title `Connection check`, and prompt `A paper boat on a desk`. Have it report the job ID. No browser is needed.
2. In another project or MCP client on the same computer, use `job_status` with that ID. Expect `awaiting_operator` and no result file.
3. Optionally call `browser_handoff` for the same ID. Expect `execution_mode: preview_only` and `external_calls: 0`. The returned link is not permission to generate anything.

| What you see | What to check |
| --- | --- |
| The tools are missing | Check that the client registered the server for the current project or user and that it points to the virtual environment's Python and `bridge.py` by absolute path. Reload the MCP server or start a new session. |
| `Unknown job ID.` | Confirm the ID and compare the two clients' state locations. If both use the default, both must launch the same checkout of `bridge.py`. If either sets `FLOW_BRIDGE_DIR`, configure both to use the same absolute local state directory and restart them. |
| You see a handoff but no generated file | That is expected: the default workflow does not generate or download media. |

## Zero-credit simulation

`python -m unittest -v` runs integration tests against the official MCP SDK over stdio. The tests use synthetic files and a temporary database. For an interactive simulation, draft a synthetic job, then run:

```text
python bridge.py pilot-prepare JOB_ID sim-local 8 10
```

Those integers are **simulated** cost and budget, not prices. In an MCP client, call `pilot_claim`, then `pilot_attempt` with the returned token, simulated cost 8 and one simulated output. Another instance can read the result state and call `pilot_observe` with a fake receipt such as `sim-demo`. Import a synthetic fixture with the local CLI to finish. Never perform a browser submit based on a simulation response.

Default storage is the ignored `local-state/` directory. It contains real prompts and any imported files, so do not share it. For separate profiles, set `FLOW_BRIDGE_DIR` to an absolute local path. Multiple clients cooperate only if they use the same database on the same computer. Do not place it on a network or sync share.

More: [Pilot design and limitations (Korean)](BROWSER-PILOT.md) · [Codex MCP](https://developers.openai.com/codex/mcp/) · [Claude Code MCP](https://code.claude.com/docs/en/mcp) · [Antigravity MCP](https://antigravity.google/docs/ide/mcp/).

한국어 요약: 기존 웹 구독을 활용하기 위해 여러 에이전트가 로컬 작업을 공유하는 실험용 MCP입니다. 현재 브라우저 자동 생성은 지원하지 않습니다.

## License

[MIT](LICENSE).
