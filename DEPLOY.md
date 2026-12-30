# Deploy Deal Shepherd on a Fly Sprite

Verified against Fly's official docs on 2026-12-30:
- Connectors: https://docs.fly.io/sprites/concepts/connectors
- Find/use connectors on Sprites 2: https://docs.fly.io/sprites/sprites-2/connectors
- `fly sprites create`: https://docs.fly.io/flyctl/cmd/fly_sprites_create

## Billing guardrails (read first)

- New Fly account: **$1 welcome credit, no card, valid 7 days**. The Free
  plan's $5/month usage requires adding a card — **we do not add one**.
- Rates: CPU $0.0385/CPU-hour (active CPU only), memory $0.021875/GB-hour,
  storage ~$0.02/GB-month cold. A sleeping Sprite costs ~storage only.
- This app: one patrol per click, no resident loop, no model calls.
  A demo session should cost cents. **If the dashboard shows usage
  approaching the $1 credit, stop the Sprite and report — do not bind a
  card to continue.**

## Steps

### 0. Account (Fei, manual)
Register at fly.io, **skip card entry**. Confirm the $1 welcome credit is
visible in billing before creating anything.

### 1. Install flyctl + log in (local machine)
```sh
curl -L https://fly.io/install.sh | sh
fly auth login
fly version   # need v0.5.34+ for `fly sprites connectors`
```

### 2. Create the Sprite (small + short idle timeout)
```sh
fly sprites create deal-shepherd --skip-console --idle-timeout 10m \
  --max-cpus 2 --max-ram-gb 2 --service http:8080
```

### 3. GitHub connector (dashboard, Fei approves OAuth)
1. Fly dashboard → your organization → **Connectors** → **Add connection**
   → **GitHub** → approve the OAuth consent (use the account that owns the
   public report repo; grant repo write scope if asked).
2. Open the connector → **Access Configuration** → Name Prefix
   `deal-shepherd` → **Save**.
   Connectors are **deny-by-default**: without this step every call 403s.
3. Optional hardening: endpoint allow-list `/repos/<owner>/<repo>/contents/*`
   (API-only setting) so this Sprite can only touch the report path.

### 4. Copy code in + register service (inside Sprite)
```sh
fly sprites exec -s deal-shepherd -- mkdir -p /home/sprite/deal-shepherd
# copy this folder in (scp/rsync/git clone of the public repo)
fly sprites console -s deal-shepherd
cd /home/sprite/deal-shepherd
python3 -m unittest discover -s tests -v
sprite-env connectors find github     # expect match: connected
python3 agent.py connector            # same check via the agent
REPORT_REPO=<owner>/<repo> sprite-env service register http --port 8080 -- python3 agent.py serve
```
> Note: exact `sprite-env service register` syntax should be confirmed with
> `sprite-env service --help` / `/.fly/AGENTS.md` inside the Sprite on first
> login — Sprites 2 ships agent instructions there. Adjust if it differs;
> do not guess twice.

### 5. Verify end-to-end (the demo path)
1. Open the Sprite's public URL → ugly-sweater UI loads with real deals.
2. Click **摇铃巡检 Run patrol** → report regenerates.
3. Click **发日报 Publish** → a new commit appears in the report repo.
4. In the Sprite: `env | grep -i -E 'token|secret|key'` → nothing. That
   empty grep is the screenshot that proves the connector story.
5. Check Fly billing: usage still well inside the $1 credit.

## Failure modes (from official docs)
- `403 connection denies all sprites by default` → step 3.2 not saved.
- `403 endpoint not allowed` → allow-list too narrow.
- `401` from gateway → call didn't originate inside a Sprite.
- OAuth `failed to exchange authorization code` → restart connection flow.
- Connector `match: restricted/available` → agent prints `next_step`;
  follow it, then re-run `python3 agent.py connector`.
