"""Command-line entry point and live refresh loop."""

from __future__ import annotations

import argparse
import sys
import time
from urllib.parse import urlsplit

from rich.console import Console

from . import __version__
from .client import APIError, Config, ConfigError, Snapshot, fetch_snapshot
from .ui import render


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="litellm-burn",
        description="Live team/model spend dashboard for a LiteLLM proxy.",
    )
    p.add_argument("--base-url", help="Proxy URL (else $LITELLM_BASE_URL / $SG_AI_GATEWAY)")
    p.add_argument("--key", help="Admin key (else $LITELLM_KEY / $SG_AI_KEY)")
    p.add_argument("-i", "--interval", type=float, default=30.0, help="Refresh seconds (default 30)")
    p.add_argument("-1", "--once", action="store_true", help="Render once and exit (no live loop)")
    p.add_argument("--version", action="version", version=f"litellm-burn {__version__}")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    console = Console()
    try:
        cfg = Config.resolve(args.base_url, args.key)
    except ConfigError as e:
        console.print(f"[red]{e}[/red]")
        return 2

    host = urlsplit(cfg.base_url).hostname or cfg.base_url

    try:
        snap: Snapshot = fetch_snapshot(cfg)
    except APIError as e:
        console.print(f"[red]Could not reach proxy:[/red] {e}")
        return 1

    if args.once:
        console.print(render(snap, host))
        return 0

    from rich.live import Live

    err: str | None = None
    try:
        with Live(render(snap, host), console=console, screen=True, refresh_per_second=4) as live:
            while True:
                time.sleep(args.interval)
                try:
                    snap = fetch_snapshot(cfg)
                    err = None
                except APIError as e:
                    err = str(e)  # keep last good snapshot, surface the error
                live.update(render(snap, host, err))
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
