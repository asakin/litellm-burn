"""Rich rendering for the spend dashboard."""

from __future__ import annotations

from datetime import datetime

from rich.console import Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from .client import Snapshot, TeamSpend

BAR_WIDTH = 22


def _bar(value: float, peak: float, color: str) -> Text:
    if peak <= 0:
        return Text("░" * BAR_WIDTH, style="grey37")
    filled = max(0, min(BAR_WIDTH, round(BAR_WIDTH * value / peak)))
    return Text("█" * filled + "░" * (BAR_WIDTH - filled), style=color)


def _budget_cell(t: TeamSpend) -> Text:
    if not t.max_budget:
        return Text("—", style="grey42")
    pct = (t.week / t.max_budget * 100) if t.max_budget else 0
    color = "green" if pct < 60 else "yellow" if pct < 90 else "red"
    win = f"/{t.budget_window}" if t.budget_window else ""
    return Text(f"{pct:.0f}% of ${t.max_budget:g}{win}", style=color)


def _teams_table(snap: Snapshot) -> Table:
    peak = max((t.week for t in snap.teams), default=0.0)
    tbl = Table(box=None, pad_edge=False, expand=True)
    tbl.add_column("Team", style="bold", ratio=1, no_wrap=True)
    tbl.add_column("", width=BAR_WIDTH, no_wrap=True)
    tbl.add_column("Today", justify="right", width=10, no_wrap=True)
    tbl.add_column("Week", justify="right", width=10, no_wrap=True)
    tbl.add_column("Budget", justify="right", width=16, no_wrap=True)

    shown = [t for t in snap.teams if t.week > 0 or t.max_budget] or snap.teams
    for t in shown:
        tbl.add_row(
            t.alias,
            _bar(t.week, peak, "cyan"),
            Text(f"${t.day:,.2f}", style="white"),
            Text(f"${t.week:,.2f}", style="bold white"),
            _budget_cell(t),
        )
        if t.top_spender and t.top_spender_week > 0:
            tbl.add_row(
                Text(f"  ↳ top: {t.top_spender}", style="grey58"),
                "",
                "",
                Text(f"${t.top_spender_week:,.2f}", style="grey58"),
                "",
            )
    return tbl


def _models_table(snap: Snapshot, limit: int = 8) -> Table:
    rows = snap.models_week[:limit]
    peak = max((s for _, s in rows), default=0.0)
    tbl = Table(box=None, pad_edge=False, expand=True)
    tbl.add_column("Model", ratio=1, no_wrap=True)
    tbl.add_column("", width=BAR_WIDTH, no_wrap=True)
    tbl.add_column("Week", justify="right", width=10, no_wrap=True)
    for model, spend in rows:
        tbl.add_row(model, _bar(spend, peak, "magenta"), Text(f"${spend:,.2f}", style="bold white"))
    if not rows:
        tbl.add_row(Text("no model spend this week", style="grey42"), "", "")
    return tbl


def render(snap: Snapshot, host: str, error: str | None = None) -> Group:
    w = snap.windows
    now = datetime.now().strftime("%a %b %-d  %-I:%M:%S %p")

    header = Text()
    header.append("LiteLLM Spend  ", style="bold")
    header.append(host, style="cyan")
    header.append(f"     today ({w.label_today()}) ", style="grey58")
    header.append(f"${snap.today_total:,.2f}", style="bold white")
    header.append(f"     this week ({w.label_week()}) ", style="grey58")
    header.append(f"${snap.week_total:,.2f}", style="bold green")

    footer = Text(now, style="grey42")
    footer.append("    refresh on interval · Ctrl+C to quit", style="grey37")
    if error:
        footer = Text(f"⚠ {error}  (showing last good data)  ", style="red") + Text("\n") + footer

    return Group(
        Panel(header, border_style="grey37", padding=(0, 1)),
        Panel(_teams_table(snap), title="TEAMS", title_align="left", border_style="grey37", padding=(0, 1)),
        Panel(_models_table(snap), title="MODELS · this week", title_align="left", border_style="grey37", padding=(0, 1)),
        footer,
    )
