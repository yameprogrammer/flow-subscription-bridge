# Release candidate checklist

This is an unofficial Windows-first candidate. Core preview is suitable for onboarding. Live modes are opt-in. Do not advertise automatic browser compatibility for a host just because it can read MCP state.

| Host / path | What the evidence covers | Status |
| --- | --- | --- |
| Antigravity App, Windows, user-level | Existing jobs visible from another project | Verified live |
| Antigravity App, Windows, Flow image | One 0-credit image, approved 2K download, direct collection from the browser session; PNG byte count and SHA-256 checked independently | Verified live |
| Codex app-server, Windows | `job_status` read the same Antigravity image job from outside the plugin checkout; bytes and SHA-256 matched | Verified local RPC, not model-driven chat |
| Codex and Claude Code setup CLI, Windows | User-level register, inspect outside checkout, and unregister in isolated settings | Verified without changing personal configuration |
| Codex desktop chat, Windows | The user queried Antigravity's previously imported PNG via `job_status`; state, size and full SHA-256 matched | Verified in normal chat |
| Claude Code, Windows, user-level | `claude mcp get` reported connected outside the checkout; signed-in model tool call not run | Transport verified; chat unverified |
| Flow Music, browser followed by local manual import | One original WAV previously generated in the browser and registered; job visible in Antigravity | Verified manual path only |
| Flow Music, Antigravity live generation | Exact visible one-output quote, fresh owner authorization, single submit, approved WAV direct import | Not verified live; experimental |
| Flow Music WAV direct collection guard | Existing official WAV revalidated in a temporary local job/store; bytes and SHA-256 matched | File handling only, no new provider request |
| Other browser hosts and OS versions | Approved-storage layout, provider UI and live workflows | Not verified |

The signed-in Windows Chrome Producer composer and model controls did not expose an explicit output count and exact total charge during a read-only check. No music was submitted. Use the manual handoff when those controls cannot be verified.

## Before publishing

- Run `python -m unittest -v` after installing the pinned requirements in a clean venv. Verify the installed server over stdio with a different working directory and a temporary state directory.
- Check user-level setup using harmless fixtures in an isolated profile. Keep settings, approval files, browser paths, prompts, stored results, and account data out of the release. Never publish local state or configuration backups.
- Keep preview as the default. Test unknown/changed provider quotes, duplicate or expired approvals, concurrent arming, interrupted submission, and incorrect WAV paths without visiting the provider. Verify the earlier image workflow still works.
- Validate real music only with separate authorization after the official browser explicitly shows exact total cost and output count. If there is no exact quote or download evidence, stop and keep the live row unverified. Never treat a plan's published rate or an account balance as the quote.
- When marking a host verified, record the precise action and result, not browser screenshots, private IDs, prompts, or account details. Tag the source only after a final source allowlist review.

## Suggested release notes

Adds user-level Antigravity registration, Windows browser-session image collection, and printable install commands for Codex and Claude Code. Adds an opt-in Flow Music workflow with one-shot approval and WAV collection, pending an approved real provider run. Existing preview and manual import remain available.
