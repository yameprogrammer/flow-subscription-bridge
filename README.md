# Flow Subscription Bridge

An unofficial local MCP bridge for keeping Google Flow and Flow Music jobs, browser handoffs, and downloaded originals together. It does not call Google generation APIs, transmit account credentials, or buy credits. A separate browser performs actions using the user's own session and permissions.

**v0.3.0-rc.1 release candidate:** preview is the default for installers below. Live image is opt-in. Live Music is experimental: if the official UI does not explicitly display the exact total cost and one output, live generation must stop. See [what was actually tested](RELEASE-CHECKLIST.md).

## 1. Install in a stable directory

Clone the candidate tag into a stable path: `git clone --branch v0.3.0-rc.1 https://github.com/yameprogrammer/flow-subscription-bridge.git`. Python 3.11 is the tested baseline. Run these commands in the checkout.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest -v
```

On macOS/Linux, use `python3.11 -m venv .venv` and `./.venv/bin/python`. The tests use temporary databases and files; they do not generate media or spend credits.

## 2. Register your client once

**Codex or Claude Code:** run one of the following. It **prints** commands; it does not edit either client's configuration. Run the printed check first. If the name is already in use, inspect its scope and paths instead of replacing it. Only run the remove command if you want to undo your own registration.

```powershell
.\.venv\Scripts\python.exe tools/client_setup.py codex
.\.venv\Scripts\python.exe tools/client_setup.py claude
```

The commands use each client's own registration CLI and absolute paths. Claude uses user scope explicitly. See [Codex MCP](https://developers.openai.com/codex/mcp/) and [Claude Code MCP](https://code.claude.com/docs/en/mcp). The configuration is user-wide on that computer, not shared with other people.

**Antigravity:** the installer writes a single user-level entry, preserves unrelated entries, and refuses to overwrite an entry it cannot identify. Start in core mode.

```powershell
.\.venv\Scripts\python.exe tools/antigravity_setup.py install
.\.venv\Scripts\python.exe tools/antigravity_setup.py check
```

To switch an installer-owned entry, remove it with the **old** mode, then install with the new one, using the same checkout and venv. For example, `remove --mode core`, then `install --mode live-image`. Arguments are appended to `tools/antigravity_setup.py`. Modes are `core`, `live-image`, `live-music`, and `live-media`. This changes tool exposure, not what a browser is authorized to do. In Antigravity, restart `flow_bridge` in the MCP manager and open a fresh conversation. An old workspace entry with the same name can override the user entry; compare scopes before changing anything. Uninstalling an entry does not delete jobs or results.

## 3. Verify from another project

Ask the agent to use only `flow_bridge.job_status` for an existing job ID. If you have none, create a `draft_job` with a disposable title and prompt, then look it up. No website, upload, or generation is needed. With an imported result, compare the ID, state, byte count and SHA-256 in both clients. If the tool is absent, check registration scope and restart. If the tool responds “Unknown job ID,” check that both clients point to the same absolute `FLOW_BRIDGE_DIR` on the **same machine**. Local browser capabilities are separate from MCP availability.

## Preview and manual import

`draft_job` saves a local draft; `browser_handoff` returns a prompt and provider link, not authorization. If you create and download an original yourself, run `python bridge.py import-result JOB_ID PATH` using the project venv, then check `job_status`. Normal preview does not open a browser, upload, submit, or spend credits.

The ignored `local-state/` contains private prompts, status and results. Keep it off shared drives and out of Git. Its location can be set with an absolute `FLOW_BRIDGE_DIR`. The bridge is **not** a security boundary between local programs running as the same user. Connect only trusted clients and do not expose this stdio server publicly.

## Optional live modes

### Flow image (Antigravity, Windows)

The operator first runs `python bridge.py authorize-flow-image JOB_ID --minutes 15`. The browser must verify image mode, **one output and 0 credits**, then use `flow_image_plan` / `flow_image_arm`. After arm there is only one permitted submission; never resubmit to resolve uncertainty. If Antigravity saves the approved original in its browser sandbox, pass the verified project URL, exact basename and `browser_session_id` to `flow_image_collect`. Do not copy it to Downloads or scan other sessions. The ordinary Downloads basename route remains available for image only.

#### Lightweight image browser run

The image plan now returns `browser_profile: text_first_v1`. Give the plan to the
client's official browser in one handoff. Use labels and a scoped text snapshot
first. If a required preflight fact is absent there, inspect it visually once;
stop rather than guessing a missing total. At the Generate boundary, return the
verified quote for `flow_image_arm`, then resume the same tab after it succeeds.
During generation use a bounded browser wait, or at most two delayed text checks.
If the outcome is unclear, recover the existing result separately; never submit again.

The browser still uses its own signed-in session, tools and permission prompts.
This is a client instruction profile, not a headless browser or an enforced
token cap. For a fair A/B test, use the same model and a fresh session for each
run. Record browser tool calls, screenshot count, elapsed time and available
usage readings, separately from Google Flow credits. The bridge does not infer
token totals from filenames or file sizes. No change to Flow Music.

### Flow Music (experimental, Antigravity on Windows)

Use [Flow Music's official site](https://www.flowmusic.app/). Its [plan pricing](https://www.flowmusic.app/pricing) describes credits but **does not establish the quote shown for a particular job**. A remaining balance, per-item estimate, or lack of a cost display is not a quote.

1. Draft a `flow_music` job. Inspect the official browser UI without submitting. Continue only if it explicitly shows **one output** and an exact **total** generation cost, including an explicit zero where applicable.
2. The owner separately authorizes the matching total with `python bridge.py authorize-flow-music JOB_ID --credits N --minutes 15` in the same state directory. Replace `N` with the observed total. Do not choose a number to guess the price.
3. After `flow_music_plan`, re-check the unchanged prompt, one output, exact total and browser session. Arm with `flow_music_arm`; the tool records an uncertain outcome **before** the agent submits once. An absent, ambiguous, or changed quote means stop. If the response is uncertain or the browser closes, do not click again or reauthorize the same job.
4. After the browser grants and saves the original WAV, use `flow_music_collect` with that session URL, exact browser session UUID and basename. No fallback to arbitrary paths, other sessions, copied downloads, or converted files. If this chain cannot be verified, leave the result uncollected or use the separate manual workflow without retrying the submission.

The bridge can enforce local job state and input constraints. Browser observations are supplied by the agent and are not independently verified by MCP. Never bypass the browser's own prompts or the provider's limits. The music path is not considered end-to-end verified until an actual approved run demonstrates these steps.

## 한국어 안내

한 번 설치하면 같은 PC의 다른 프로젝트에서도 연결할 수 있습니다. 처음에는 기본 모드로 초안 등록과 결과 조회만 확인하세요. 이미지 생성은 Antigravity에서 0크레딧 1회 검증을 마쳤습니다. 음악은 브라우저에서 직접 만든 뒤 WAV를 등록하는 방식이 검증됐고, 에이전트 실행은 실험 단계입니다. 생성 버튼 앞에서 결과 수와 총 크레딧을 확인할 수 없다면 수동 모드를 사용하세요.

## Development and license

[Release and evidence checklist](RELEASE-CHECKLIST.md) · [Synthetic pilot notes](BROWSER-PILOT.md) · [MIT license](LICENSE).
