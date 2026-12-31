---
name: colab-credits-operator
description: Operate Google Colab compute units cleanly and ToS-compliantly via google-colab-cli. Covers smart GPU selection (L4/A100/G4), safe retry discipline (COLAB_CLI_ASSIGN_RETRIES=0 and stopping on outcome 5), browser-to-CLI handoff (including adopting unassigned [?] runtimes), Google Drive binding and caching, fast rsync-over-SSH transfers, detached execution with heartbeats, local-first credit savings, and mandatory teardown verification. Works with any coding agent (Claude Code, Codex, Hermes, Antigravity, or plain terminal).
---

# Colab Credits Operator

Single-account, ToS-compliant workflow for getting real GPU work out of Google Colab compute units (including Google AI Pro/Ultra credit bundles) without wasting hours on hung retries, broken downloads, lost runs, or idle burn.

Tested against `google-colab-cli 0.8.1` on Linux and WSL2.

## 1. Quick Setup & Auth

Install once (on Windows, run inside **WSL2** rather than native `colab.exe`):

```bash
uv tool install google-colab-cli
```

- **Headless / agent auth (`--auth=adc`, recommended):** Mint Application Default Credentials with all four required scopes (`colaboratory` and `userinfo.email` are required by the session backend; `openid` and `cloud-platform` are required by `gcloud`):
  ```bash
  gcloud auth application-default login \
    --scopes=openid,https://www.googleapis.com/auth/cloud-platform,https://www.googleapis.com/auth/userinfo.email,https://www.googleapis.com/auth/colaboratory
  ```
- **Interactive auth (`--auth=oauth2`, default):** Triggers a one-time browser login and caches the token in the OS keyring.
- **Verify auth and balance in one step:**
  ```bash
  colab whoami
  colab usage
  ```
- **Do not confuse `colab auth` with CLI login.** `colab auth` injects *VM-side* GCP credentials into the kernel for BigQuery/GCS. CLI 401/403 errors mean missing CLI login or scopes — check `colab whoami`.

## 2. Getting the Right GPU (Smart Picking & Clean Retries)

Always check live rates with `colab usage` before allocating. Observed December 2026 rates (subject to change):

| Tier | VRAM | Observed CU/hr | Best for |
| --- | ---: | ---: | --- |
| `L4` | 24 GB | ~2.7–2.8 | Light training, evals, and **video export (has NVENC; A100 does not)** |
| `A100` | 40 GB | ~9.59 | Mid-size runs when G4/80G are unavailable |
| `G4` | 96 GB | ~12.35 | **RTX PRO 6000 Blackwell** — observed cheaper/hr than A100 80 GB with +16 GB VRAM |
| `A100` | 80 GB | ~13.10 | Heavy runs when G4 is unavailable |

### When legacy CLI assignment stalls on HTTP 503

The legacy `/tun/m/assign` path in `google-colab-cli` can hang ~30s and return HTTP 503 even when the browser assigns GPUs normally. Try these in order (single account only):

1. **Disable hidden retries first:** Set `COLAB_CLI_ASSIGN_RETRIES=0` (the default is `3` with exponential backoff, which adds ~3 minutes of waiting per failed request).
2. **Try the public API:** `COLAB_CLI_PUBLIC_API=1 colab --public-api new -s <name> --gpu G4` (switches to `colaboratory.googleapis.com/v1beta/runtimes`).
3. **Try official Colab MCP** (`googlecolab/colab-mcp`), or **allocate in the browser UI** and adopt the runtime into CLI (Section 3).
4. **Off-peak hours:** Late night / early morning local time typically has much higher A100/G4 availability.

### Clean retry discipline (strictly single-account & ToS-compliant)

- Check `colab sessions` **before** every allocation attempt and after any timeout or ambiguous error.
- **Never run parallel allocators** against the same account.
- **Inspect HTTP 503 response bodies.** Capacity-full and endpoint/account blocks both return HTTP `503`. If the response body contains `"outcome": 5`, **stop immediately** and check the Colab web UI — do not loop retries.
- On HTTP `412`, respect the concurrency limit (wait or finish an existing job; mixed tiers like T4 + L4 can sometimes coexist when two identical GPUs cannot).
- **One account only.** Do not script multi-account failover.
- **Verify the actual hardware immediately after provisioning** (do not assume the request succeeded with the expected card):
  ```bash
  echo "import subprocess; print(subprocess.check_output(['nvidia-smi','--query-gpu=name,memory.total','--format=csv,noheader'], text=True))" | colab exec -s <name>
  ```
  Note: `G4` reports as `NVIDIA RTX PRO 6000 Blackwell Server Edition`.

## 3. Browser ↔ CLI Handoff

- **CLI → Browser (built in):** Opens the web UI attached to your existing CLI VM without allocating a second billable GPU:
  ```bash
  colab url -s <name> --open
  ```
- **Browser → CLI (adopt an unassigned `[?]` runtime):** `colab-cli 0.8.1` has no built-in `colab attach` command, so browser-started VMs appear as `[?] m-s-xxxx` in `colab sessions`. Use the bundled helper (`scripts/adopt_browser_session.py`) to register it into `sessions.json` using `colab-cli`'s own `list_assignments()` API:
  ```bash
  # Use the Python interpreter from the `colab` binary shebang (or `uv run --with google-colab-cli python`)
  COLAB_PY="$(head -n1 "$(command -v colab)" | sed 's/^#!//')"
  "$COLAB_PY" scripts/adopt_browser_session.py --list
  "$COLAB_PY" scripts/adopt_browser_session.py --name mygpu
  colab status -s mygpu
  ```
- **SSH, VS Code Remote, `scp`, and `rsync`:** `colab ssh --proxy-mode -s <name>` bridges the runtime over stdio as an OpenSSH `ProxyCommand`. If a dead client leaves an HTTP `429` SSH lock, append `--force`.

## 4. Binding Google Drive & Fast Large-File Transfers

- **Mount interactively once at the start.** `colab drivemount -s <name>` (and `drive.mount('/content/drive')`) requires a human browser consent click. If you need Drive, start in the browser (or run `colab url -s <name> --open`), mount `/content/drive`, then hand the runtime back to your CLI/agent.
- **Keep project folders lean.** Avoid directories with `>10,000` files in MyDrive root or your working folder — Google Drive mounts can time out or raise `OSError: [Errno 5]`. Use a dedicated `/content/drive/MyDrive/<project>/` directory.
- **Stage hot I/O on `/content/`.** Copy datasets and active checkpoints to local VM SSD (`/content/`), compute there, and flush checkpoints back to Drive.
- **Cache compiled binaries and wheels on Drive.** Storing prebuilt CUDA/C++ binaries (for example `llama.cpp` builds matched to the GPU arch), tokenizer files, and dependency caches lets a fresh VM bootstrap in seconds instead of burning paid GPU time compiling on every reconnect.
- **Never use `colab download` for multi-GB files.** It buffers the entire file in memory over the Jupyter contents API (observed stalling at ~19.8 GB RSS on 15 GiB files). Stream over SSH instead:
  ```bash
  scripts/rsync_colab.sh pull mygpu /content/out/model.gguf ./model.gguf
  # Push local files up:
  scripts/rsync_colab.sh push mygpu ./bundle.tgz /content/bundle.tgz
  # If a stale SSH slot returns HTTP 429, append --force:
  scripts/rsync_colab.sh pull mygpu /content/out/ ./out/ --force
  ```
  (Observed on a G4 run: `~30 MB/s`, `~8m55s` for a 15 GiB file, resumable with `--partial --append-verify`.)
- **Fallback without SSH:** Split into 96 MB chunks with SHA-256 checksums (`tar cf - dir | split -b 96m - part.` + `sha256sum part.* > SUMS`), download chunks, verify hashes, and reassemble.

## 5. Keeping the GPU Alive & Surviving Disconnects

Treat every Colab VM as preemptible. Idle disconnects trigger after code execution stops; standard sessions cap around ~12 hours (Pro+ background execution up to ~24 hours, never guaranteed), and `/content/` wipes on teardown.

1. **Detach long jobs from the local client.** Launch training/quantization jobs with `setsid nohup ... > /content/run.log 2>&1 & echo $! > /content/run.pid` (or inside `tmux`), writing explicit `.done` / `.failed` marker files. If your local agent or terminal restarts, the remote GPU job keeps running.
2. **Always use `-f <script.py>` (or piped stdin) with `colab exec` and inspect output.** Verify commands actually executed rather than assuming inline snippets ran.
3. **Run a lightweight heartbeat.** Poll without disturbing GPU compute:
   ```bash
   colab exec -s <name> --env HEARTBEAT_LOG=/content/run.log -f scripts/heartbeat.py
   ```
4. **Checkpoint incrementally off-box.** Mirror completed layers/checkpoints to Drive or local disk as they finish, and keep an idempotent 1-command bootstrap script so resuming on a fresh VM takes minutes.

## 6. Optimizing Colab vs Local GPU & Teardown Hygiene

- **Debug locally before renting a GPU.** Fix syntax errors, tensor shapes, data loaders, and dry-run smoke tests on local CPU/GPU before paying per hour on Colab.
- **Fit more into one card:** Use `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True` and chunked matmul/decode loops before jumping up a GPU tier.
- **One-shot self-cleaning scripts:** Use `colab run` (or the shebang below) — it allocates a VM, runs the script with proper exit-code propagation, writes `[colab]` chatter to stderr, and **auto-stops even on crash**:
  ```python
  #!/usr/bin/env -S colab run --gpu L4
  ```
- **Isolate parallel agents:** Pass `--config /tmp/<job>.json` so independent agents never overwrite each other's `sessions.json`.
- **Export reproducible notebooks:** `colab log -s <name> -o summary.ipynb` captures the full CLI session history automatically.
- **Know when to leave Colab:** Jobs requiring `>236 GB` local disk, guaranteed multi-day uptime, or guaranteed multi-GPU concurrency belong on dedicated rental/cloud boxes (Vast, RunPod, Vertex). Never run tunnels or prohibited workloads on the free tier.

### Mandatory teardown gate

Before finishing any session:

1. Verify every important artifact off-box with `sha256sum`.
2. Stop the runtime explicitly: `colab stop -s <name>`.
3. Confirm zero active sessions and `0.00/hr` burn:
   ```bash
   colab sessions
   colab usage
   ```
