# Agent Notes, CLI Flags & Field Receipts

Everything technical that didn't belong in a plain-English social thread lives here: exact environment variables, CLI flags, HTTP status diagnostics, copy-paste snippets, and December 2026 field observations.

Strictly **single-account and ToS-compliant**. Tested against `google-colab-cli 0.8.1+` on Linux, macOS, and WSL2 (use WSL2 on Windows rather than native `colab.exe`).

---

## 1. CLI Auth, Env Vars & Key Flags

| Variable / Flag | Default | Why it matters |
| --- | --- | --- |
| `COLAB_CLI_ASSIGN_RETRIES=0` | `3` | Disables hidden retries (default adds ~3 min of exponential backoff per failed assign request). |
| `COLAB_CLI_PUBLIC_API=1` / `--public-api` | off | Switches from legacy `/tun/m/assign` to `colaboratory.googleapis.com/v1beta/runtimes` when legacy assign stalls on HTTP `503`. |
| `--auth=adc` | `oauth2` | Best for headless/agent use. Requires all 4 scopes below (`colab whoami` verifies). |
| `--config /tmp/<job>.json` | `~/.config/colab-cli/sessions.json` | Isolates `sessions.json` so parallel agents do not overwrite each other's session state. |
| `colab ssh --proxy-mode -s <name> --force` | off | Clears stale HTTP `429` SSH slot locks left by dead clients. |
| `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True` | off | Reduces CUDA allocator fragmentation so larger models/batches fit before upgrading GPU tier. |

### Mint ADC with all required scopes (headless/agent auth)

```bash
gcloud auth application-default login \
  --scopes=openid,https://www.googleapis.com/auth/cloud-platform,https://www.googleapis.com/auth/userinfo.email,https://www.googleapis.com/auth/colaboratory
colab whoami
colab usage
```

**Important:** `colab auth` injects *VM-side* GCP credentials into the kernel (for BigQuery/GCS). It is **not** CLI login.

---

## 2. Error-Handling Cheatsheet

| Symptom / Code | Meaning | Action |
| --- | --- | --- |
| `HTTP 503` (capacity) | Requested GPU pool is full or legacy `/tun/m/assign` stalled (~30s timeout). | With `COLAB_CLI_ASSIGN_RETRIES=0`, try `--public-api`, official Colab MCP (`googlecolab/colab-mcp`), or allocate in the browser UI and adopt via `scripts/adopt_browser_session.py`. |
| `HTTP 503` with `"outcome": 5` in body | Account/endpoint block (even plain CPU rejects quickly). | **Hard stop immediately.** Kill retry wrappers, check the Colab web UI, do not spin up failover accounts. |
| `HTTP 412` | Concurrency limit hit (often triggered by two identical GPUs). | Check `colab sessions` and wait or finish the active job. Mixed tiers (e.g. `T4 + L4`) can sometimes coexist when same-tier requests return `412`. |
| `HTTP 401` / `403` | Missing/expired CLI credentials or scopes. | Run `colab whoami`, re-mint ADC with all 4 scopes above (do not run `colab auth`). |
| `HTTP 429` on SSH | Previous SSH client exited uncleanly and left a slot lock. | Reconnect with `colab ssh --proxy-mode -s <name> --force`. |
| `OSError: [Errno 5]` / Drive timeout | Too many files in Drive root or working directory (`>10,000` items). | Use a lean dedicated folder (`/content/drive/MyDrive/<project>/`), stage active I/O on `/content/`. |

### Provisioning guardrails for agents

- Always run `colab sessions` **before** each assign attempt and after any timeout or ambiguous response.
- Never run parallel allocators against the same account.
- **Single account only.** Never script multi-account failover.
- Always pass an explicit `-s <name>` to avoid ambiguous random session names.
- Verify the actual card right after provisioning (`G4` reports as `NVIDIA RTX PRO 6000 Blackwell Server Edition`):
  ```bash
  echo "import subprocess; print(subprocess.check_output(['nvidia-smi','--query-gpu=name,memory.total','--format=csv,noheader'], text=True))" | colab exec -s <name>
  ```

---

## 3. Browser ↔ CLI Handoff

- **CLI → Browser (no double billing):**
  ```bash
  colab url -s <name> --open
  ```
- **Browser → CLI (adopt unassigned `[?]` VM):**
  `google-colab-cli 0.8.1` has no built-in `attach` command, so browser-allocated runtimes show as `[?]` in `colab sessions`. Use `scripts/adopt_browser_session.py`, which reads `list_assignments()` and writes the session entry into `sessions.json`:
  ```bash
  COLAB_PY="$(head -n1 "$(command -v colab)" | sed 's/^#!//')"
  "$COLAB_PY" scripts/adopt_browser_session.py --list
  "$COLAB_PY" scripts/adopt_browser_session.py --name mygpu
  colab status -s mygpu
  ```
  Supports `--endpoint`, `--config`, `--auth oauth2|adc`, `--public-api`, `--dry-run`, and `--overwrite`.

---

## 4. Detached Execution & Heartbeats

Treat every Colab VM as preemptible (~12 hr standard ceiling; Pro+ background execution up to ~24 hr, never guaranteed; `/content/` wipes on teardown).

- **Detach long runs** so local terminal/agent restarts cannot kill the remote GPU job:
  ```bash
  setsid nohup python3 -u train.py > /content/run.log 2>&1 < /dev/null &
  echo $! > /content/run.pid
  ```
  Wrap multi-step pipelines with explicit `.done` / `.failed` marker files (or run inside `tmux`).
- **Use `-f <script.py>` (or piped stdin) with `colab exec`** and verify output — do not assume inline one-liners ran silently.
- **Heartbeat check** without disturbing GPU compute:
  ```bash
  colab exec -s <name> --env HEARTBEAT_LOG=/content/run.log -f scripts/heartbeat.py
  ```

---

## 5. Google Drive & Large-File Transfers

- Mount Drive interactively **once** when starting in the browser (or right after `colab url -s <name> --open`) before handing off to an agent — `colab drivemount` requires browser consent.
- Keep Drive folders under **10,000 items** to avoid mount timeouts / `OSError: [Errno 5]`.
- Copy hot datasets to local VM SSD (`/content/`), train/eval there, and flush checkpoints back to Drive.
- **Cache compiled binaries and wheels on Drive** (e.g., architecture-matched `llama.cpp` builds, tokenizers, wheel caches) so a fresh VM starts in seconds instead of rebuilding on paid GPU time.
- **Do not use `colab download` for multi-GB files.** It buffers the full file in RAM over the Jupyter contents API. Use `scripts/rsync_colab.sh` instead:
  ```bash
  ./scripts/rsync_colab.sh pull mygpu /content/out/model.gguf ./model.gguf
  ./scripts/rsync_colab.sh push mygpu ./bundle.tgz /content/bundle.tgz
  # Clear stale HTTP 429 SSH slot lock:
  ./scripts/rsync_colab.sh pull mygpu /content/out/ ./out/ --force
  ```
- **No-SSH chunked fallback:**
  ```bash
  tar cf - my_dir | split -b 96m - part.
  sha256sum part.* > SUMS
  # After downloading and verifying `sha256sum -c SUMS`:
  cat part.* | tar xf -
  ```

---

## 6. Local-First Habits, One-Shot Runs & Teardown

- Debug syntax, tensor shapes, data loaders, and tiny smoke tests **locally** before renting a live GPU.
- Use `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True` and chunked matrix/decode loops before bumping up a GPU tier.
- **Self-cleaning one-shot shebang** (allocates VM, propagates exit code, auto-stops even on crash):
  ```python
  #!/usr/bin/env -S colab run --gpu L4
  ```
- **Export reproducible notebooks automatically:**
  ```bash
  colab log -s <name> -o summary.ipynb
  ```
- **Mandatory teardown gate:**
  1. Verify every output artifact off-box with `sha256sum`.
  2. Run `colab stop -s <name>`.
  3. Confirm `colab sessions` shows `0` active and `colab usage` shows `0.00/hr`.

---

## 7. Observed December 2026 Field Notes

Rates and availability fluctuate by tier, region, and time — always check `colab usage` live before provisioning.

### Observed compute units / hr (`n=1` snapshots, Dec 2026)

| Tier | VRAM | Observed CU/hr | Notes |
| --- | ---: | ---: | --- |
| `L4` | 24 GB | `2.73` | Also saw `2.81` on a separate snapshot. Has **NVENC** hardware video encoding (A100 does not). |
| `A100` | 40 GB | `9.59` | Fallback mid-high tier when G4/80G are contended. |
| `G4` | 96 GB | `12.35` | **RTX PRO 6000 Blackwell** — observed cheaper/hr than A100 80 GB with +16 GB more VRAM. |
| `A100` | 80 GB | `13.10` | Heavy runs when G4 is unavailable. |

### Observed transfer & run receipts (Dec 2026)

- **15 GiB GGUF pull off G4 (`n=1`):** `colab download` hit `~19.8 GB` RAM RSS and stalled/canceled at `14 min`; `rsync` over `colab ssh --proxy-mode` finished in **`8m 55s` (`~30 MB/s`, resumable with `--partial --append-verify`)**.
- **L4 quant sweep:** **17 Qwen4 quant configs** completed for **`27.89 CU`** (paired with local anchor runs).
- **G4 96 GB full pass:** Full Muse-Glimmer SweetSpot run completed for **`86.64 CU`** (`346.38 -> 259.74`), after `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True` + chunked decode cleared a `15.84 GiB` temporary OOM.
- **When to use another provider:** Jobs needing `>236 GB` local scratch disk, guaranteed multi-day uptime, or guaranteed multi-GPU concurrency belong on dedicated rentals/cloud boxes (Vast, RunPod, Vertex). Never run tunnels or prohibited workloads on the free tier.
