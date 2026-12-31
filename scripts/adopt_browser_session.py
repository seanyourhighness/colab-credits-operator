#!/usr/bin/env python3
"""Adopt an existing browser-allocated Google Colab runtime into google-colab-cli.

`colab-cli` shows browser-started runtimes as `[?]` in `colab sessions` because
they are not yet recorded in `~/.config/colab-cli/sessions.json`. This helper
uses `colab-cli`'s own `list_assignments()` API to register an unassigned runtime
under a local session name so `colab exec`, `colab status`, `colab ssh --proxy-mode`,
and `colab stop` can operate on it immediately.

Run with the Python interpreter inside your `google-colab-cli` environment, e.g.:
    "$(head -n1 "$(command -v colab)" | sed 's/^#!//')" scripts/adopt_browser_session.py --list
    "$(head -n1 "$(command -v colab)" | sed 's/^#!//')" scripts/adopt_browser_session.py --name mygpu
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path
from typing import Any, Optional


def _import_colab_cli():
    try:
        from colab_cli.auth import AuthProvider
        from colab_cli.common import State, _apply_proxy_info
        from colab_cli.state import SessionState

        return AuthProvider, State, SessionState, _apply_proxy_info
    except ImportError as exc:
        print(
            "Error: google-colab-cli is not importable in this Python environment.\n"
            "Install it with: uv tool install google-colab-cli\n"
            "Then invoke this script using the interpreter from the `colab` binary shebang,\n"
            "or run: uv run --with google-colab-cli python scripts/adopt_browser_session.py ...",
            file=sys.stderr,
        )
        raise SystemExit(1) from exc


def _build_session_state(SessionState: Any, _apply_proxy_info: Any, name: str, assignment: Any) -> Any:
    """Create a SessionState from a ListedAssignment without exposing proxy tokens."""
    variant = getattr(getattr(assignment, "variant", None), "name", None) or str(
        getattr(assignment, "variant", "DEFAULT")
    )
    accelerator = getattr(getattr(assignment, "accelerator", None), "value", None) or str(
        getattr(assignment, "accelerator", "NONE")
    )
    machine_shape = getattr(getattr(assignment, "machine_shape", None), "name", None) or str(
        getattr(assignment, "machine_shape", "STANDARD")
    )
    proxy_info = assignment.runtime_proxy_info
    session = SessionState(
        name=name,
        token=proxy_info.token,
        url=proxy_info.url,
        endpoint=assignment.endpoint,
        variant=variant,
        accelerator=accelerator,
        machine_shape=machine_shape,
    )
    _apply_proxy_info(session, proxy_info)
    return session


def _fmt_assignment(a: Any, local_name: Optional[str]) -> str:
    tag = local_name if local_name else "?"
    acc = getattr(getattr(a, "accelerator", None), "value", str(getattr(a, "accelerator", "NONE")))
    var = getattr(getattr(a, "variant", None), "name", str(getattr(a, "variant", "DEFAULT")))
    shape = getattr(getattr(a, "machine_shape", None), "name", str(getattr(a, "machine_shape", "STANDARD")))
    return f"[{tag}] {a.endpoint} | Hardware: {acc} | Shape: {shape} | Variant: {var}"


def adopt_assignment(
    state: Any,
    SessionState: Any,
    _apply_proxy_info: Any,
    *,
    name: Optional[str] = None,
    endpoint: Optional[str] = None,
    list_only: bool = False,
    dry_run: bool = False,
    force_overwrite: bool = False,
) -> int:
    sessions, assignments = state.sync_sessions()
    if not assignments:
        print("No active Colab assignments found on server.", file=sys.stderr)
        return 1

    name_by_endpoint = {s.endpoint: s.name for s in sessions.values()}

    if list_only:
        for a in assignments:
            print(_fmt_assignment(a, name_by_endpoint.get(a.endpoint)))
        return 0

    if not name or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", name):
        print(
            "Error: --name must match [A-Za-z0-9][A-Za-z0-9._-]{0,63} when adopting.",
            file=sys.stderr,
        )
        return 2

    if name in sessions and not force_overwrite:
        print(
            f"Error: local session '{name}' already exists (endpoint {sessions[name].endpoint}). "
            "Pick a different --name or pass --overwrite.",
            file=sys.stderr,
        )
        return 1

    if endpoint:
        matches = [a for a in assignments if a.endpoint == endpoint]
        if not matches:
            print(f"Error: endpoint '{endpoint}' not found on server.", file=sys.stderr)
            return 1
        target = matches[0]
    else:
        untracked = [a for a in assignments if a.endpoint not in name_by_endpoint]
        if len(untracked) == 1:
            target = untracked[0]
        elif len(untracked) == 0:
            print(
                "All active server assignments are already tracked locally. "
                "Pass --endpoint <id> to re-register one explicitly.",
                file=sys.stderr,
            )
            return 1
        else:
            print(
                "Multiple untracked assignments found; re-run with --endpoint <id>:",
                file=sys.stderr,
            )
            for a in untracked:
                print(" ", _fmt_assignment(a, None), file=sys.stderr)
            return 1

    session = _build_session_state(SessionState, _apply_proxy_info, name, target)
    print(("Would adopt: " if dry_run else "Adopted: ") + _fmt_assignment(target, name))
    if not dry_run:
        state.store.add(session)
        print(f"Saved to {state.store.path}")
        print(f"Next: colab status -s {name}")
        print(
            f"Verify GPU: echo \"import subprocess; print(subprocess.check_output("
            f"['nvidia-smi','--query-gpu=name,memory.total','--format=csv,noheader'],text=True))\" "
            f"| colab exec -s {name}"
        )
    return 0


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        description="Register a browser-allocated Google Colab runtime in google-colab-cli state."
    )
    ap.add_argument("--list", action="store_true", help="List server assignments and exit.")
    ap.add_argument("-s", "--name", help="Local session name to assign to the adopted runtime.")
    ap.add_argument("-e", "--endpoint", help="Specific server endpoint ID to adopt (e.g. m-s-xxxx).")
    ap.add_argument("--config", help="Custom path to sessions.json for isolated agent state.")
    ap.add_argument(
        "--auth",
        choices=("oauth2", "adc"),
        default="oauth2",
        help="Auth provider matching your colab CLI setup (default: oauth2).",
    )
    ap.add_argument(
        "--public-api",
        action="store_true",
        default=os.environ.get("COLAB_CLI_PUBLIC_API", "").lower() in ("1", "true", "yes"),
        help="Use colaboratory.googleapis.com public API instead of legacy /tun/m.",
    )
    ap.add_argument("--dry-run", action="store_true", help="Show what would be written without saving.")
    ap.add_argument("--overwrite", action="store_true", help="Allow overwriting an existing local name.")
    return ap.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    args = parse_args(argv)
    AuthProvider, State, SessionState, _apply_proxy_info = _import_colab_cli()

    state = State()
    if args.config:
        state.config_path = str(Path(args.config).expanduser())
    state.auth_provider = AuthProvider.ADC if args.auth == "adc" else AuthProvider.OAUTH2
    if args.public_api:
        state.use_public_api = True

    return adopt_assignment(
        state,
        SessionState,
        _apply_proxy_info,
        name=args.name,
        endpoint=args.endpoint,
        list_only=args.list,
        dry_run=args.dry_run,
        force_overwrite=args.overwrite,
    )


if __name__ == "__main__":
    raise SystemExit(main())
