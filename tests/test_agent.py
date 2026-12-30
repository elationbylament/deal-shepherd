import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import agent  # noqa: E402

NOW = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc)
fmt = lambda dt: dt.isoformat()  # noqa: E731


def deal(title, url, hours=None, verified=False):
    return agent.Deal(title, url, "test",
                      None if hours is None else fmt(NOW + timedelta(hours=hours)),
                      [], verified)


class HerdTest(unittest.TestCase):
    def test_sorts_by_deadline_no_deadline_last(self):
        flock = agent.herd([deal("c", "https://x/c"),
                            deal("b", "https://x/b", 50),
                            deal("a", "https://x/a", 5)], NOW)
        self.assertEqual([d.title for d in flock], ["a", "b", "c"])

    def test_dedupes_and_drops_expired(self):
        flock = agent.herd([deal("a", "https://x/a", 5),
                            deal("a2", "https://x/a/", 6),
                            deal("old", "https://x/old", -1)], NOW)
        self.assertEqual([d.title for d in flock], ["a"])

    def test_urgency_buckets(self):
        self.assertEqual(deal("a", "u", 3).urgency(NOW), "tonight")
        self.assertEqual(deal("a", "u", 48).urgency(NOW), "soon")
        self.assertEqual(deal("a", "u", 200).urgency(NOW), "grazing")
        self.assertEqual(deal("a", "u").urgency(NOW), "no-deadline")
        self.assertEqual(deal("a", "u", -1).urgency(NOW), "expired")


class ReportTest(unittest.TestCase):
    def test_markdown_labels_unverified_and_official(self):
        deals = agent.herd([deal("Tip", "https://x/t", 5),
                            deal("Real", "https://x/r", 9, verified=True)], NOW)
        md = agent.render_markdown(deals, ["note"], NOW)
        self.assertIn("unverified tip", md)
        self.assertIn("official source", md)
        self.assertIn("放羊日报", md)
        self.assertIn("token", md)  # connector explanation present

    def test_sample_flock_offline(self):
        deals, notes = agent.patrol(NOW, offline=True)
        self.assertEqual(len(deals), 3)  # expired sample herded out
        self.assertTrue(all("SAMPLE" in d.title for d in deals))


class ConnectorTest(unittest.TestCase):
    def test_gateway_discovery_parses_nested(self):
        data = {"match": "connected",
                "connector": {"gateway_base_url": "http://sprite.internal/v1/gateway/github/conn_1"}}
        self.assertEqual(agent._find_gateway(data),
                         "http://sprite.internal/v1/gateway/github/conn_1")

    def test_no_authorization_header_in_gateway_calls(self):
        src = Path(agent.__file__).read_text(encoding="utf-8")
        gateway_fn = src.split("def _gateway_request")[1].split("def publish_report")[0]
        self.assertNotIn('"Authorization"', gateway_fn)

    def test_publish_requires_repo(self):
        import os
        old = os.environ.pop("REPORT_REPO", None)
        try:
            result = agent.publish_report(Path("x.md"), NOW)
            self.assertFalse(result["ok"])
            self.assertIn("REPORT_REPO", result["error"])
        finally:
            if old:
                os.environ["REPORT_REPO"] = old


if __name__ == "__main__":
    unittest.main()
