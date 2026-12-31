# colab-credits-operator

Agent-agnostic skill and CLI helpers for getting real GPU work out of Google Colab compute units (including Google AI Pro/Ultra credit bundles) without wasting hours on hung retries, broken downloads, lost runs, or idle burn.

Strictly **single-account and ToS-compliant**. Tested against `google-colab-cli 0.8.1+` on Linux, macOS, and WSL2.

> **Looking for exact CLI flags, env vars, error codes, and copy-paste agent snippets?** Start with **[AGENT_NOTES.md](AGENT_NOTES.md)**. For agent-loadable instructions, see **[SKILL.md](SKILL.md)**.

## What this solves

- **Smart GPU picking:** Live `colab usage` checks and observed Dec 2026 rates (`L4 24 GB ~2.7–2.8`, `A100 40 GB ~9.59`, `G4 96 GB RTX PRO 6000 ~12.35`, `A100 80 GB ~13.10` CU/hr — rates fluctuate; L4 includes NVENC while A100 does not).
- **Clean retry discipline:** Sets `COLAB_CLI_ASSIGN_RETRIES=0` to skip the default ~3-minute hidden retry hang, uses `--public-api` / Colab MCP / browser allocation when legacy `/tun/m/assign` stalls on HTTP `503`, and stops immediately on `"outcome": 5` instead of looping blindly.
- **Browser ↔ CLI handoff:** Uses `colab url -s <name> --open` for CLI → browser, plus `scripts/adopt_browser_session.py` to adopt unassigned `[?]` browser-allocated VMs into `google-colab-cli` via `list_assignments()`.
- **Google Drive binding & binary caching:** Mounts Drive interactively once up front, avoids `>10,000`-file folders (`Errno 5`), stages hot inputs on `/content/`, and caches compiled binaries/wheels on Drive for fast reconnects.
- **Fast large-file transfers:** Streams multi-GB files with `scripts/rsync_colab.sh` (`rsync` over `colab ssh --proxy-mode`) instead of `colab download` (which buffers entire files in RAM over the Jupyter contents API), with `--force` for stale HTTP `429` SSH locks.
- **Detached execution & heartbeats:** Runs long jobs with `setsid nohup` or `tmux` + PID files + `.done`/`.failed` markers, plus `scripts/heartbeat.py` to check GPU, disk, Drive, and log tails without disturbing training.
- **Local-first savings & teardown gate:** Smoke-tests locally before renting a GPU, uses `colab run` auto-stop shebangs for one-shot jobs, verifies `sha256sum` off-box, runs `colab stop`, and confirms `colab sessions` shows `0` active (`0.00/hr`).

## Contents

```text
colab-credits-operator/
├── SKILL.md                          # Agent-agnostic skill instructions
├── scripts/
│   ├── adopt_browser_session.py      # Register a browser-started [?] VM in sessions.json
│   ├── heartbeat.py                  # Lightweight GPU/disk/Drive/job status probe
│   └── rsync_colab.sh                # Resumable rsync pull/push over `colab ssh --proxy-mode`
├── README.md
└── LICENSE
```

## Install as an agent skill

Install `google-colab-cli` first (on Windows, use **WSL2**):

```bash
uv tool install google-colab-cli
```

Clone into your shared skills directory (used by Claude Code, Codex, Hermes, Antigravity, and other agents that load `SKILL.md` skills):

```bash
git clone https://github.com/seanyourhighness/colab-credits-operator.git ~/.agents/skills/colab-credits-operator
```

For tools that read a separate skills path (for example `~/.claude/skills/` or `~/.codex/skills/`), symlink or copy the directory there.

## Standalone terminal usage

### 1. Adopt a browser-started GPU into `colab` CLI

Invoke with the Python interpreter inside your `google-colab-cli` environment:

```bash
COLAB_PY="$(head -n1 "$(command -v colab)" | sed 's/^#!//')"
"$COLAB_PY" scripts/adopt_browser_session.py --list
"$COLAB_PY" scripts/adopt_browser_session.py --name mygpu
colab status -s mygpu
```

Supports `--endpoint`, `--config`, `--auth oauth2|adc`, `--public-api`, `--dry-run`, and `--overwrite`.

### 2. Stream large files via `rsync` over Colab SSH

```bash
./scripts/rsync_colab.sh pull mygpu /content/out/model.gguf ./model.gguf
./scripts/rsync_colab.sh push mygpu ./bundle.tgz /content/bundle.tgz
# Clear a stale HTTP 429 SSH slot lock from a dead client:
./scripts/rsync_colab.sh pull mygpu /content/out/ ./out/ --force
```

### 3. Run a lightweight remote heartbeat

```bash
colab exec -s mygpu --env HEARTBEAT_LOG=/content/run.log -f scripts/heartbeat.py
```

## License

MIT — see [LICENSE](LICENSE).
