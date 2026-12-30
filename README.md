# 🧶🐑 Deal Shepherd — 放羊日报

A personal agent that lives on a **Fly.io Sprite**, patrols public freebie
sources, herds every deal into a daily report sorted by deadline, and
publishes the report to GitHub **through a Sprites connector** — so the
GitHub token never enters the Sprite.

Built for **Fly.io Hack-mas 2026**. The interface wears a deliberately
hideous Christmas sweater. The labels, however, are honest: official-source
deals and unverified community tips are marked as such, expired deals are
herded out, and nothing is ever claimed automatically.

## What it does

1. **Patrol** — Epic Games Store free-game promotions (official public
   endpoint) + recent Hacker News free-tier/credit stories (community tips,
   labelled unverified). No logins, no keys, no personal data. A failing
   source is reported, never fatal; offline it falls back to a clearly
   labelled sample flock.
2. **Herd** — dedupe by URL, drop expired, bucket by urgency
   （今晚赶回圈 <24h / 快到圈口 <72h / 还在吃草 / 没写截止）, sort soonest-first.
3. **Publish** — render `reports/YYYY-MM-DD.md` （放羊日报） and commit it to a
   public repo via the GitHub connector gateway. The code sends **no
   `Authorization` header**; the gateway identifies the Sprite and attaches
   the stored credential. Connector discovery is automatic via
   `sprite-env connectors find github` (no hard-coded connection id).

## Run it

Zero dependencies — Python 3.10+ standard library only.

```sh
python3 agent.py serve            # ugly-sweater UI on $PORT (8080)
python3 agent.py run              # one patrol -> reports/<date>.md/.json
python3 agent.py run --offline    # sample flock only, no network
python3 agent.py connector        # is the GitHub connector usable here?
REPORT_REPO=owner/repo python3 agent.py publish   # patrol + commit report
python3 -m unittest discover -s tests -v
```

Endpoints: `/` UI · `/healthz` · `/api/report.json` ·
`POST /api/run` · `POST /api/publish` · `/api/connector`

## On a Sprite

See [DEPLOY.md](DEPLOY.md). Short version: create the Sprite, add the
GitHub connector in the Fly dashboard and grant this Sprite access
(deny-by-default — skipping this leaves the agent locked out), copy this
folder in, register the HTTP service on port 8080.

## Design notes

- **Secret stays off the Sprite** is the feature, not a footnote: the demo
  shows a real GitHub commit landing while `env` on the Sprite contains no
  token at all.
- **Honest labels**: a deal aggregator that marks unverified tips as
  verified is just spam with better typography.
- **Cheap by construction**: single patrol per run, no resident loop, no
  model calls — built to demo inside Fly's $1 no-card welcome credit.
