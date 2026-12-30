#!/usr/bin/env python3
"""Deal Shepherd — a personal deal-herding agent for Fly.io Hack-mas.

Runs on a Fly Sprite. It patrols public, no-key deal sources, herds what it
finds into a daily report sorted by deadline, and publishes that report to a
GitHub repo through a Sprites connector — so the GitHub token never enters
the Sprite. This code never sends an Authorization header to GitHub; the
Sprites gateway identifies the calling Sprite and attaches the credential.

Zero dependencies: Python 3.10+ standard library only, so a fresh Sprite can
run it as-is and the $1 welcome credit is spent on demoing, not installing.

Usage:
    python3 agent.py serve            # ugly-sweater web UI on $PORT (8080)
    python3 agent.py run              # one patrol -> reports/<date>.md + .json
    python3 agent.py run --offline    # patrol over bundled sample data only
    python3 agent.py publish          # run, then commit report via connector
    python3 agent.py connector        # check GitHub connector discovery

Environment:
    PORT                     web port (default 8080)
    REPORT_REPO              owner/repo the daily report is committed to
    GITHUB_GATEWAY_BASE_URL  override connector discovery (local testing)
    DEAL_SHEPHERD_OFFLINE=1  never touch the network for sources
"""

from __future__ import annotations

import base64
import html
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPORTS = ROOT / "reports"
BEIJING = timezone(timedelta(hours=8))
USER_AGENT = "DealShepherd/1.0 (+Fly Hack-mas; public-source patrol)"


# --------------------------------------------------------------------------
# Data model
# --------------------------------------------------------------------------

@dataclass
class Deal:
    title: str
    url: str
    source: str
    deadline: str | None = None          # ISO 8601, or None if unknown
    conditions: list[str] = field(default_factory=list)
    verified: bool = False               # only True for official-source data
    note: str = ""

    def deadline_dt(self) -> datetime | None:
        if not self.deadline:
            return None
        try:
            dt = datetime.fromisoformat(self.deadline.replace("Z", "+00:00"))
        except ValueError:
            return None
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

    def hours_left(self, now: datetime) -> float | None:
        dt = self.deadline_dt()
        return None if dt is None else (dt - now).total_seconds() / 3600

    def urgency(self, now: datetime) -> str:
        h = self.hours_left(now)
        if h is None:
            return "no-deadline"
        if h < 0:
            return "expired"
        if h <= 24:
            return "tonight"        #赶羊回圈：今晚截止
        if h <= 72:
            return "soon"
        return "grazing"


def herd(deals: list[Deal], now: datetime) -> list[Deal]:
    """Dedupe by URL, drop expired, sort: soonest deadline first,
    no-deadline deals last (stable, so source order survives)."""
    seen: set[str] = set()
    unique: list[Deal] = []
    for d in deals:
        key = d.url.strip().lower().rstrip("/")
        if key in seen or d.urgency(now) == "expired":
            continue
        seen.add(key)
        unique.append(d)
    far = datetime.max.replace(tzinfo=timezone.utc)
    return sorted(unique, key=lambda d: d.deadline_dt() or far)


# --------------------------------------------------------------------------
# Sources (public, no key, no login, no personal data)
# --------------------------------------------------------------------------

def _get_json(url: str, timeout: float = 12.0):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def fetch_epic_free() -> list[Deal]:
    """Epic Games Store free-game promotions (public storefront endpoint)."""
    url = ("https://store-site-backend-static-ipv4.ak.epicgames.com"
           "/freeGamesPromotions?locale=en-US&country=US&allowCountries=US")
    data = _get_json(url)
    elements = (data.get("data", {}).get("Catalog", {})
                .get("searchStore", {}).get("elements", []))
    deals: list[Deal] = []
    for el in elements:
        promos = (el.get("promotions") or {}).get("promotionalOffers") or []
        for group in promos:
            for offer in group.get("promotionalOffers", []):
                price = (el.get("price") or {}).get("totalPrice") or {}
                if price.get("discountPrice") not in (0, None):
                    continue
                slug = el.get("productSlug") or el.get("urlSlug") or ""
                deals.append(Deal(
                    title=f"Epic free game: {el.get('title', 'Untitled')}",
                    url=f"https://store.epicgames.com/en-US/p/{slug}" if slug
                        else "https://store.epicgames.com/en-US/free-games",
                    source="Epic Games Store (official endpoint)",
                    deadline=offer.get("endDate"),
                    conditions=["Epic account", "keep forever once claimed"],
                    verified=True,
                ))
    return deals


def fetch_hn_freebies(now: datetime) -> list[Deal]:
    """Recent Hacker News stories about free tiers/credits (Algolia API).
    Community tips: never marked verified, deadline unknown."""
    since = int((now - timedelta(days=7)).timestamp())
    deals: list[Deal] = []
    for query in ("free credits", "free tier"):
        params = urllib.parse.urlencode({
            "query": query, "tags": "story",
            "numericFilters": f"created_at_i>{since}",
            "hitsPerPage": 8,
        })
        data = _get_json(f"https://hn.algolia.com/api/v1/search?{params}")
        for hit in data.get("hits", []):
            title = (hit.get("title") or "").strip()
            # Algolia relevance is loose; a deal title must say so itself.
            if not re.search(r"(?<![\w-])free\b|credit|giveaway|no card|trial",
                             title, re.IGNORECASE):
                continue
            url = hit.get("url") or (
                f"https://news.ycombinator.com/item?id={hit.get('objectID')}")
            if title:
                deals.append(Deal(
                    title=title, url=url,
                    source="Hacker News (community tip, unverified)",
                    conditions=["check official page before claiming"],
                    verified=False,
                ))
    return deals


def sample_deals(now: datetime) -> list[Deal]:
    """Bundled sample flock so the demo works offline. Clearly labelled."""
    fmt = lambda dt: dt.astimezone(timezone.utc).isoformat()  # noqa: E731
    return [
        Deal("SAMPLE: $5 API credit, no card", "https://example.com/sample-credit",
             "sample data", fmt(now + timedelta(hours=9)),
             ["new users", "no card"], False, "demo placeholder"),
        Deal("SAMPLE: free game weekend", "https://example.com/sample-game",
             "sample data", fmt(now + timedelta(days=2)),
             ["account required"], False, "demo placeholder"),
        Deal("SAMPLE: open-source licence giveaway",
             "https://example.com/sample-licence", "sample data",
             fmt(now + timedelta(days=6)), ["students"], False,
             "demo placeholder"),
        Deal("SAMPLE: expired voucher (should be herded out)",
             "https://example.com/sample-expired", "sample data",
             fmt(now - timedelta(hours=3)), [], False, "demo placeholder"),
    ]


def patrol(now: datetime, offline: bool = False) -> tuple[list[Deal], list[str]]:
    """One patrol. A failing source never sinks the flock; it is reported."""
    notes: list[str] = []
    deals: list[Deal] = []
    if offline:
        return herd(sample_deals(now), now), ["offline: sample flock only"]
    for name, fn in (("Epic", fetch_epic_free),
                     ("Hacker News", lambda: fetch_hn_freebies(now))):
        try:
            found = fn()
            deals.extend(found)
            notes.append(f"{name}: {len(found)} deal(s)")
        except Exception as exc:  # noqa: BLE001 - report, don't crash
            notes.append(f"{name}: unreachable ({type(exc).__name__})")
    if not deals:
        notes.append("no live deals reached; showing sample flock")
        deals = sample_deals(now)
    return herd(deals, now), notes


# --------------------------------------------------------------------------
# Report rendering （放羊日报）
# --------------------------------------------------------------------------

URGENCY_LABEL = {
    "tonight": "🔥 今晚赶回圈 (ends <24h)",
    "soon": "⏰ 快到圈口 (ends <72h)",
    "grazing": "🌿 还在吃草 (later)",
    "no-deadline": "❓ 没写截止 (no deadline stated)",
}


def render_markdown(deals: list[Deal], notes: list[str], now: datetime) -> str:
    day = now.astimezone(BEIJING).strftime("%Y-%m-%d")
    lines = [
        f"# 🐑 放羊日报 · Deal Shepherd Daily — {day}",
        "",
        f"Herded by a personal agent on a Fly Sprite at "
        f"{now.astimezone(BEIJING).strftime('%H:%M')} (Beijing). "
        f"{len(deals)} deal(s) in the pen, soonest deadline first. "
        "Unverified community tips are labelled; always check the official "
        "page before claiming. No accounts were logged into, nothing was "
        "claimed automatically.",
        "",
    ]
    for bucket in ("tonight", "soon", "grazing", "no-deadline"):
        group = [d for d in deals if d.urgency(now) == bucket]
        if not group:
            continue
        lines += [f"## {URGENCY_LABEL[bucket]}", ""]
        for d in group:
            dl = d.deadline_dt()
            when = (dl.astimezone(BEIJING).strftime("%m-%d %H:%M") + " Beijing"
                    if dl else "deadline not stated")
            badge = "✅ official source" if d.verified else "⚠️ unverified tip"
            lines.append(f"- **[{d.title}]({d.url})** — {when} · {badge}")
            lines.append(f"  - source: {d.source}")
            if d.conditions:
                lines.append(f"  - conditions: {'; '.join(d.conditions)}")
            if d.note:
                lines.append(f"  - note: {d.note}")
        lines.append("")
    lines += ["---", "Patrol notes: " + "; ".join(notes),
              "Published via a Sprites GitHub connector — the GitHub token "
              "never entered the Sprite. 🧶"]
    return "\n".join(lines) + "\n"


def write_report(deals, notes, now) -> tuple[Path, Path]:
    REPORTS.mkdir(exist_ok=True)
    day = now.astimezone(BEIJING).strftime("%Y-%m-%d")
    md_path = REPORTS / f"{day}.md"
    json_path = REPORTS / f"{day}.json"
    md_path.write_text(render_markdown(deals, notes, now), encoding="utf-8")
    json_path.write_text(json.dumps(
        {"date": day, "generated_at": now.isoformat(), "notes": notes,
         "deals": [asdict(d) for d in deals]},
        ensure_ascii=False, indent=2), encoding="utf-8")
    return md_path, json_path


# --------------------------------------------------------------------------
# GitHub publishing through the Sprites connector (no token on the Sprite)
# --------------------------------------------------------------------------

def _find_gateway(obj) -> str | None:
    if isinstance(obj, dict):
        val = obj.get("gateway_base_url")
        if isinstance(val, str) and val:
            return val
        for v in obj.values():
            found = _find_gateway(v)
            if found:
                return found
    elif isinstance(obj, list):
        for v in obj:
            found = _find_gateway(v)
            if found:
                return found
    return None


def discover_github_gateway() -> tuple[str | None, str]:
    """Ask the Sprite what connectors it may use. Returns (base_url, note).

    On Sprites 2: `sprite-env connectors find github` reports match +
    connector.gateway_base_url. We never hard-code a connection id and
    never see a token."""
    override = os.environ.get("GITHUB_GATEWAY_BASE_URL", "").strip()
    if override:
        return override.rstrip("/"), "gateway from GITHUB_GATEWAY_BASE_URL"
    try:
        proc = subprocess.run(
            ["sprite-env", "connectors", "find", "github"],
            capture_output=True, text=True, timeout=30)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None, ("sprite-env not available (not on a Sprite?). "
                      "Set GITHUB_GATEWAY_BASE_URL for local testing.")
    out = proc.stdout.strip()
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        return None, f"could not parse sprite-env output: {out[:200]}"
    match = data.get("match")
    if match != "connected":
        nxt = data.get("next_step") or "grant this Sprite access in the " \
              "Fly dashboard: organization → Connectors → GitHub → " \
              "Access Configuration → Save."
        return None, f"GitHub connector match={match!r}. Next step: {nxt}"
    gateway = _find_gateway(data)
    if not gateway:
        return None, "connector connected but no gateway_base_url reported"
    return gateway.rstrip("/"), "gateway discovered via sprite-env"


def _gateway_request(gateway: str, method: str, path: str,
                     payload: dict | None = None) -> tuple[int, dict]:
    """Call the GitHub API through the connector gateway.

    Deliberately NO Authorization header: the gateway identifies this
    Sprite and attaches the stored credential itself."""
    url = f"{gateway}/{path.lstrip('/')}"
    body = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=body, method=method, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read().decode() or "{}")
        except Exception:  # noqa: BLE001
            return exc.code, {}


def publish_report(md_path: Path, now: datetime) -> dict:
    repo = os.environ.get("REPORT_REPO", "").strip()
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        return {"ok": False,
                "error": "set REPORT_REPO=owner/repo (the public report repo)"}
    gateway, note = discover_github_gateway()
    if not gateway:
        return {"ok": False, "error": note}
    day = now.astimezone(BEIJING).strftime("%Y-%m-%d")
    path = f"reports/{day}.md"
    api = f"repos/{repo}/contents/{path}"
    status, existing = _gateway_request(gateway, "GET", api)
    payload = {
        "message": f"🐑 放羊日报 {day} (Deal Shepherd patrol)",
        "content": base64.b64encode(md_path.read_bytes()).decode(),
    }
    if status == 200 and existing.get("sha"):
        payload["sha"] = existing["sha"]
    status, resp = _gateway_request(gateway, "PUT", api, payload)
    if status in (200, 201):
        commit = (resp.get("commit") or {}).get("html_url", "")
        return {"ok": True, "repo": repo, "path": path, "commit": commit,
                "note": note}
    return {"ok": False, "error": f"GitHub via connector returned {status}: "
            f"{resp.get('message', resp)}", "note": note}


# --------------------------------------------------------------------------
# Ugly-sweater web UI (the whole point: gloriously, deliberately tacky)
# --------------------------------------------------------------------------

def render_page(deals: list[Deal], notes: list[str], now: datetime) -> str:
    cards = []
    for d in deals:
        dl = d.deadline_dt()
        when = (dl.astimezone(BEIJING).strftime("%m-%d %H:%M") + " 北京时间"
                if dl else "没写截止")
        cards.append(f"""
        <article class="deal {d.urgency(now)}">
          <div class="sheep">🐑</div>
          <h3><a href="{html.escape(d.url)}">{html.escape(d.title)}</a></h3>
          <p class="when">⏰ {when} · {URGENCY_LABEL[d.urgency(now)]}</p>
          <p>{'✅ 官方源' if d.verified else '⚠️ 线报未核实'} · {html.escape(d.source)}</p>
          <p class="cond">{html.escape('; '.join(d.conditions))}</p>
        </article>""")
    sheep_bar = "🐑" * min(len(deals), 12) + "🚧"
    return f"""<!doctype html><html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Deal Shepherd · 放羊日报</title><style>
body{{margin:0;font-family:Georgia,'Songti SC',serif;color:#fff8e7;
background:repeating-linear-gradient(45deg,#8f1d22 0 28px,#14532d 28px 56px,#8f1d22 56px 84px)}}
header{{text-align:center;padding:28px 16px 8px;text-shadow:2px 2px 0 #0008}}
h1{{font-size:clamp(30px,6vw,54px);margin:0;letter-spacing:1px}}
.knit{{height:26px;background:repeating-linear-gradient(90deg,#fbbf24 0 14px,#fff8e7 14px 28px,#dc2626 28px 42px,#166534 42px 56px);
border-block:4px dashed #fff8e7}}
main{{max-width:880px;margin:0 auto;padding:18px}}
.bar{{background:#14532d;border:4px dashed #fbbf24;border-radius:14px;padding:12px;text-align:center;font-size:22px}}
.deal{{background:#fff8e7;color:#292524;border:5px solid #166534;border-radius:16px;
padding:14px 18px;margin:16px 0;box-shadow:6px 6px 0 #0007;position:relative}}
.deal.tonight{{border-color:#dc2626;background:#fef3c7}}
.sheep{{position:absolute;right:12px;top:8px;font-size:30px}}
a{{color:#991b1b}} .when{{font-weight:bold}} .cond{{color:#57534e}}
button{{font:inherit;font-size:18px;background:#dc2626;color:#fff;border:3px dashed #fbbf24;
border-radius:999px;padding:10px 22px;cursor:pointer;margin:4px}}
footer{{text-align:center;padding:22px;opacity:.95}}
</style></head><body>
<div class="knit"></div>
<header><h1>🧶 Deal Shepherd 🐑</h1>
<p>放羊日报 · a personal agent on a Fly Sprite herding freebies before they expire</p>
<p>GitHub token? Never entered this Sprite — publishing goes through a Sprites connector. 🎄</p>
<button onclick="act('/api/run')">🔔 摇铃巡检 Run patrol</button>
<button onclick="act('/api/publish')">📬 发日报 Publish via GitHub connector</button>
<p id="msg"></p></header>
<main><div class="bar">{sheep_bar}<br>{len(deals)} 只羊在圈里 · deals in the pen, soonest deadline first</div>
{''.join(cards) or '<p>圈里空空如也。</p>'}
<p style="text-align:center">{html.escape('; '.join(notes))}</p></main>
<footer>🧦 Ugly sweater, honest labels: unverified tips say so. Nothing is claimed automatically.</footer>
<div class="knit"></div>
<script>
async function act(p){{document.getElementById('msg').textContent='赶羊中…';
 const h={{}};if(p==='/api/publish'){{let k=sessionStorage.getItem('shepherd-key');
  if(!k){{k=prompt('Publish key （羊倌口令）');if(k)sessionStorage.setItem('shepherd-key',k);}}
  h['X-Shepherd-Key']=k||'';}}
 const r=await fetch(p,{{method:'POST',headers:h}});const j=await r.json();
 document.getElementById('msg').textContent=JSON.stringify(j);
 if(p==='/api/run')setTimeout(()=>location.reload(),900);}}
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    state: dict = {"deals": [], "notes": ["not patrolled yet"]}
    last_patrol: datetime | None = None

    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj: dict):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode(),
                   "application/json; charset=utf-8")

    def do_GET(self):  # noqa: N802
        now = datetime.now(timezone.utc)
        if self.path == "/healthz":
            return self._json(200, {"ok": True, "service": "deal-shepherd"})
        if self.path == "/api/report.json":
            return self._json(200, {"notes": self.state["notes"],
                                    "deals": [asdict(d) for d in self.state["deals"]]})
        if self.path == "/api/connector":
            gateway, note = discover_github_gateway()
            return self._json(200, {"connected": bool(gateway), "note": note})
        page = render_page(self.state["deals"], self.state["notes"], now)
        self._send(200, page.encode(), "text/html; charset=utf-8")

    def do_POST(self):  # noqa: N802
        now = datetime.now(timezone.utc)
        offline = os.environ.get("DEAL_SHEPHERD_OFFLINE") == "1"
        if self.path in ("/api/run", "/api/publish"):
            # Public URL guardrails: publishing needs the shepherd's own
            # key (NOT a GitHub token — that still never enters the
            # Sprite), and patrols cool down for 60s so a public page
            # can't be used to burn the welcome credit.
            publish_key = os.environ.get("PUBLISH_KEY", "")
            if self.path == "/api/publish" and publish_key and \
                    self.headers.get("X-Shepherd-Key") != publish_key:
                return self._json(403, {"ok": False,
                                        "error": "publish key required"})
            if Handler.last_patrol and \
                    (now - Handler.last_patrol).total_seconds() < 60 and \
                    self.state["deals"]:
                deals, notes = self.state["deals"], self.state["notes"]
                md_path, _ = write_report(deals, notes, now)
                if self.path == "/api/run":
                    return self._json(200, {"ok": True, "deals": len(deals),
                                            "report": md_path.name,
                                            "notes": notes,
                                            "cached": True})
                return self._json(200, publish_report(md_path, now))
            Handler.last_patrol = now
            deals, notes = patrol(now, offline=offline)
            md_path, _ = write_report(deals, notes, now)
            Handler.state = {"deals": deals, "notes": notes}
            if self.path == "/api/run":
                return self._json(200, {"ok": True, "deals": len(deals),
                                        "report": md_path.name, "notes": notes})
            return self._json(200, publish_report(md_path, now))
        self._json(404, {"ok": False, "error": "unknown path"})

    def log_message(self, *args):  # keep Sprite logs readable
        sys.stderr.write("deal-shepherd: %s\n" % (args[0] % args[1:]))


def serve() -> None:
    now = datetime.now(timezone.utc)
    deals, notes = patrol(now, offline=os.environ.get("DEAL_SHEPHERD_OFFLINE") == "1")
    write_report(deals, notes, now)
    Handler.state = {"deals": deals, "notes": notes}
    port = int(os.environ.get("PORT", "8080"))
    print(f"🐑 Deal Shepherd grazing on :{port} ({len(deals)} deals)")
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "serve"
    now = datetime.now(timezone.utc)
    if cmd == "serve":
        serve()
        return 0
    if cmd == "connector":
        gateway, note = discover_github_gateway()
        print(json.dumps({"connected": bool(gateway), "note": note},
                         ensure_ascii=False))
        return 0 if gateway else 1
    if cmd in ("run", "publish"):
        deals, notes = patrol(now, offline="--offline" in argv)
        md_path, json_path = write_report(deals, notes, now)
        print(f"🐑 {len(deals)} deal(s) herded -> {md_path} , {json_path}")
        print("notes:", "; ".join(notes))
        if cmd == "publish":
            result = publish_report(md_path, now)
            print(json.dumps(result, ensure_ascii=False))
            return 0 if result.get("ok") else 1
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
