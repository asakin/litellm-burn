"""LiteLLM proxy client and spend aggregation.

Talks to the open-source LiteLLM proxy admin endpoints (no Enterprise license
required) using only the standard library, then folds the daily rows into the
two windows we care about: the current ISO week and the current calendar month.

Endpoints used (all return HTTP 200 on open-source LiteLLM with an admin key):
  GET /global/spend/teams   -> daily spend per team alias
  GET /team/list            -> team aliases, budgets, members
  GET /user/list            -> user_id -> email mapping
  GET /spend/logs           -> daily per-model and per-user spend
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

# ── Configuration ─────────────────────────────────────────────────────────────
# Resolution order for the proxy URL and admin key:
#   1. explicit --base-url / --key flags (passed into Config.resolve)
#   2. generic LITELLM_BASE_URL / LITELLM_KEY env vars (preferred for OSS use)
#   3. SG_AI_GATEWAY / SG_AI_KEY env vars (convenience fallback)
BASE_URL_ENVS = ("LITELLM_BASE_URL", "SG_AI_GATEWAY")
KEY_ENVS = ("LITELLM_KEY", "LITELLM_MASTER_KEY", "SG_AI_KEY")


class ConfigError(RuntimeError):
    pass


@dataclass
class Config:
    base_url: str
    key: str

    @classmethod
    def resolve(cls, base_url: str | None = None, key: str | None = None) -> "Config":
        url = base_url or _first_env(BASE_URL_ENVS)
        tok = key or _first_env(KEY_ENVS)
        if not url:
            raise ConfigError(
                "No proxy URL. Pass --base-url or set LITELLM_BASE_URL "
                "(or SG_AI_GATEWAY)."
            )
        if not tok:
            raise ConfigError(
                "No admin key. Pass --key or set LITELLM_KEY (or SG_AI_KEY). "
                "The key must have admin scope to read org-wide spend."
            )
        if "://" not in url:
            url = "https://" + url
        return cls(base_url=url.rstrip("/"), key=tok)


def _first_env(names: tuple[str, ...]) -> str | None:
    for n in names:
        v = os.environ.get(n)
        if v:
            return v
    return None


# ── HTTP ──────────────────────────────────────────────────────────────────────
class APIError(RuntimeError):
    pass


def _get(cfg: Config, path: str, params: dict | None = None, timeout: float = 25.0):
    url = cfg.base_url + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {cfg.key}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")[:200]
        raise APIError(f"{path} -> HTTP {e.code}: {body}") from e
    except (urllib.error.URLError, TimeoutError) as e:
        raise APIError(f"{path} -> {e}") from e


# ── Windows ───────────────────────────────────────────────────────────────────
@dataclass
class Windows:
    today: date
    week_start: date  # Monday of the current week

    @classmethod
    def now(cls) -> "Windows":
        t = date.today()
        return cls(today=t, week_start=t - timedelta(days=t.weekday()))

    @property
    def fetch_start(self) -> date:
        return self.week_start

    def label_today(self) -> str:
        return f"{self.today:%a %b %-d}"

    def label_week(self) -> str:
        return f"{self.week_start:%b %-d}–{self.today:%-d}"


def _parse_day(s: str) -> date | None:
    try:
        return datetime.strptime(s[:10], "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return None


# ── Aggregated snapshot ───────────────────────────────────────────────────────
@dataclass
class TeamKey:
    token: str  # key hash, matches the per-key columns in /spend/logs
    alias: str | None
    user_id: str | None


@dataclass
class TeamSpend:
    alias: str
    day: float = 0.0
    week: float = 0.0
    max_budget: float | None = None
    budget_window: str | None = None  # LiteLLM budget_duration, e.g. "30d"
    keys: list[TeamKey] = field(default_factory=list)
    # Top spender within the team this week, attributed by key (resolved to the
    # key owner's email when the key carries a user_id, else the key alias).
    top_spender: str | None = None
    top_spender_week: float = 0.0


@dataclass
class Snapshot:
    windows: Windows
    teams: list[TeamSpend]
    models_week: list[tuple[str, float]]  # (model, spend) sorted desc, this week
    week_total: float
    today_total: float


def fetch_snapshot(cfg: Config) -> Snapshot:
    w = Windows.now()
    span = {"start_date": w.fetch_start.isoformat(), "end_date": w.today.isoformat()}

    teams_raw = _get(cfg, "/global/spend/teams", span)
    team_list = _get(cfg, "/team/list")
    users = _get(cfg, "/user/list")
    logs = _get(cfg, "/spend/logs", span)

    uid_to_email = _user_email_map(users)
    teams = _aggregate_teams(teams_raw, team_list, w)
    _attach_top_spender(teams, logs, uid_to_email, w)
    models_week = _aggregate_models(logs, w)

    week_total = sum(t.week for t in teams)
    today_total = sum(t.day for t in teams)
    teams.sort(key=lambda t: t.week, reverse=True)
    return Snapshot(w, teams, models_week, week_total, today_total)


def _user_email_map(users) -> dict[str, str]:
    rows = users.get("users", users) if isinstance(users, dict) else users
    out: dict[str, str] = {}
    for u in rows or []:
        uid = u.get("user_id")
        if uid:
            out[uid] = u.get("user_email") or u.get("user_alias") or uid
    return out


def _aggregate_teams(teams_raw: dict, team_list, w: Windows) -> list[TeamSpend]:
    by_alias: dict[str, TeamSpend] = {}

    # Seed from /team/list so every team shows with its budget + members, even
    # with zero spend in the current window.
    rows = team_list if isinstance(team_list, list) else team_list.get("teams", [])
    for t in rows or []:
        alias = t.get("team_alias") or t.get("team_id")
        by_alias[alias] = TeamSpend(
            alias=alias,
            max_budget=t.get("max_budget"),
            budget_window=t.get("budget_duration"),
            keys=[
                TeamKey(token=k.get("token"), alias=k.get("key_alias"), user_id=k.get("user_id"))
                for k in (t.get("keys") or [])
                if k.get("token")
            ],
        )

    # Fold in windowed spend from /global/spend/teams. Aliases not in /team/list
    # (e.g. the synthetic "Unassigned" bucket) are created on the fly.
    for row in teams_raw.get("daily_spend", []):
        d = _parse_day(row.get("date", ""))
        if not d:
            continue
        for alias, spend in row.items():
            if alias == "date":
                continue
            ts = by_alias.setdefault(alias, TeamSpend(alias=alias))
            amt = float(spend or 0)
            if d >= w.week_start:
                ts.week += amt
            if d == w.today:
                ts.day += amt
    return list(by_alias.values())


_LOG_META_COLS = {"startTime", "spend", "models", "users", ""}


def _attach_top_spender(teams, logs, uid_to_email, w: Windows) -> None:
    """Top spender per team this week, attributed by key.

    Spend is attributed at the key granularity (the only unambiguous unit the
    open-source proxy exposes per request) — each key belongs to exactly one
    team — then labelled by the key owner's email, falling back to the key alias
    for service keys with no user_id.
    """
    # Windowed per-key spend (this week) from the per-key columns of the logs.
    per_key: dict[str, float] = {}
    for row in logs or []:
        d = _parse_day(row.get("startTime", ""))
        if not d or d < w.week_start:
            continue
        for col, amt in row.items():
            if col in _LOG_META_COLS:
                continue
            per_key[col] = per_key.get(col, 0.0) + float(amt or 0)

    for ts in teams:
        ranked = [(k, per_key.get(k.token, 0.0)) for k in ts.keys]
        ranked = [(k, amt) for k, amt in ranked if amt > 0]
        if not ranked:
            continue
        key, amt = max(ranked, key=lambda c: c[1])
        ts.top_spender = (key.user_id and uid_to_email.get(key.user_id)) or key.alias or "unknown key"
        ts.top_spender_week = amt


def _aggregate_models(logs, w: Windows) -> list[tuple[str, float]]:
    per_model: dict[str, float] = {}
    for row in logs or []:
        d = _parse_day(row.get("startTime", ""))
        if not d or d < w.week_start:
            continue
        for model, amt in (row.get("models") or {}).items():
            per_model[model] = per_model.get(model, 0.0) + float(amt or 0)
    ranked = sorted(per_model.items(), key=lambda kv: kv[1], reverse=True)
    return [(m, s) for m, s in ranked if s > 0]
