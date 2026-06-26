# litellm-burn

A live terminal dashboard for **team and model spend** on a [LiteLLM](https://github.com/BerriAI/litellm) proxy — like a fuel gauge for your gateway. Shows, per team, spend **today** and **this week**, the **top-spending key/user** in each team, and a **per-model** breakdown, refreshing in place.

Works against the open-source LiteLLM proxy — no Enterprise license required.

```
 LiteLLM Spend  litellm.example.com     today (Fri Jun 26) $0.00     this week (Jun 22–26) $0.95
 ┌ TEAMS ───────────────────────────────────────────────────────────────────────┐
 │ Team Ariel          ████████████████████   $0.00   $0.95               —       │
 │   ↳ top: ariel@example.com                          $0.95                      │
 │ AI Gateway Tools    ░░░░░░░░░░░░░░░░░░░░    $0.00   $0.00   0% of $250/30d      │
 └────────────────────────────────────────────────────────────────────────────────┘
 ┌ MODELS · this week ──────────────────────────────────────────────────────────┐
 │ claude-sonnet-4-6   ████████████████████                            $84.33    │
 └────────────────────────────────────────────────────────────────────────────────┘
```

## Install

```sh
pipx install litellm-burn      # or: uv tool install litellm-burn
```

Requires Python 3.10+. The only dependency is [`rich`](https://github.com/Textualize/rich).

## Configure

`litellm-burn` reads two values — the proxy URL and an **admin-scoped** key
(needed to read org-wide spend):

| Source | Base URL | Key |
|---|---|---|
| flags | `--base-url` | `--key` |
| env (preferred) | `LITELLM_BASE_URL` | `LITELLM_KEY` / `LITELLM_MASTER_KEY` |
| env (fallback) | `SG_AI_GATEWAY` | `SG_AI_KEY` |

```sh
export LITELLM_BASE_URL=https://litellm.example.com
export LITELLM_KEY=sk-...            # an admin / master key
litellm-burn                          # live, refreshes every 30s
litellm-burn -i 10                    # faster refresh
litellm-burn --once                   # render once and exit
```

## What it reads

Read-only admin endpoints on your proxy: `/global/spend/teams`, `/team/list`,
`/user/list`, `/spend/logs`. Spend is attributed at the **key** granularity (the
unambiguous per-request unit), then labelled by the key owner's email, falling
back to the key alias for service keys.

## What it writes to your system

**Nothing.** No config files, no cache, no state. Configuration is via flags and
environment variables only. Uninstall with `pipx uninstall litellm-burn`.

## A note on time windows

The dashboard shows **today** and **this week** because the open-source proxy
keeps daily spend logs for a limited retention window (default ~90 days, but
often configured shorter). Longer windows (e.g. a full month) are only as
accurate as your proxy's `maximum_spend_logs_retention_period` — widen that on
the proxy and the same data becomes available here.

## License

MIT
