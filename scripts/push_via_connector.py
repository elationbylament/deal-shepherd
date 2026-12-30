#!/usr/bin/env python3
"""Create the public repo and push this folder through the Sprites GitHub
connector. Run INSIDE the Sprite: no GitHub token exists here, the gateway
attaches it. Usage: python3 scripts/push_via_connector.py [repo-name]"""
import base64
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agent import _gateway_request, discover_github_gateway  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".git", "__pycache__"}
SKIP_SUFFIXES = {".pyc", ".tgz"}


def main() -> int:
    repo_name = sys.argv[1] if len(sys.argv) > 1 else "deal-shepherd"
    gateway, note = discover_github_gateway()
    if not gateway:
        print("connector not usable:", note)
        return 1
    status, user = _gateway_request(gateway, "GET", "user")
    if status != 200:
        print("GET /user failed:", status, user.get("message"))
        return 1
    login = user["login"]
    repo = f"{login}/{repo_name}"
    status, existing = _gateway_request(gateway, "GET", f"repos/{repo}")
    if status == 404:
        status, created = _gateway_request(gateway, "POST", "user/repos", {
            "name": repo_name,
            "description": "🐑🧶 Deal Shepherd — a personal agent on a Fly "
                           "Sprite herding freebies by deadline, publishing "
                           "a daily report via a Sprites GitHub connector. "
                           "Token never enters the Sprite.",
            "homepage": "https://deal-shepherd-catou.sprites.app",
            "private": False,
            "auto_init": False,
        })
        if status not in (200, 201):
            print("create repo failed:", status, created.get("message"))
            return 1
        print("created", created.get("html_url"))
    elif status == 200:
        print("repo exists", existing.get("html_url"))
    else:
        print("GET repo failed:", status, existing.get("message"))
        return 1

    files = []
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(ROOT)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        if path.suffix in SKIP_SUFFIXES:
            continue
        if rel.parts[0] == "reports" and path.suffix == ".json":
            continue
        files.append(rel)

    for rel in files:
        api = f"repos/{repo}/contents/{rel.as_posix()}"
        status, current = _gateway_request(gateway, "GET", api)
        payload = {
            "message": f"🐑 Deal Shepherd: {rel.as_posix()}",
            "content": base64.b64encode((ROOT / rel).read_bytes()).decode(),
        }
        if status == 200 and current.get("sha"):
            remote = base64.b64decode(current.get("content", ""))
            if remote == (ROOT / rel).read_bytes():
                print(rel.as_posix(), "unchanged, skipped")
                continue
            payload["sha"] = current["sha"]
        status, resp = _gateway_request(gateway, "PUT", api, payload)
        print(rel.as_posix(), status,
              (resp.get("commit") or {}).get("html_url", resp.get("message", "")))
        if status not in (200, 201):
            return 1
    print("done:", f"https://github.com/{repo}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
