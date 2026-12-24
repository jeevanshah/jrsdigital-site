"""assets/ip-policy.json is the checked source for CGNAT facts. The deals page,
speed pages and pre-renderer keep their own copies, so make sure they agree."""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
POLICY = json.loads((ROOT / "assets/ip-policy.json").read_text(encoding="utf-8"))
SPEED = {"none": "none", "free": "opt_out_free", "paid": "paid_only", "no": "cgnat_only"}
HUB = {"none": "none", "free": "free_optout", "paid": "paid_static", "no": "cgnat"}


class IpPolicyTests(unittest.TestCase):
    def check(self, file, pattern, names, start=""):
        text = (ROOT / file).read_text(encoding="utf-8")
        text = text[text.find(start):] if start else text
        for provider, facts in POLICY.items():
            m = re.search(pattern.format(re.escape(provider)), text)
            if m:
                self.assertEqual(m.group(1), names[facts["cgnat"]], f"{provider} in {file}")

    def test_copies_match(self):
        self.check("assets/speed-tier.js", r"'{}': {{ cgnat: '(\w+)'", SPEED)
        self.check("scripts/prerender.py", r"'{}': {{'cgnat': '(\w+)'", SPEED)
        self.check("deals/index.html", r"'{}': {{\s+cgnat: '(\w+)'", HUB, "var PROVIDER_METADATA")

    def test_every_fact_has_a_source(self):
        for provider, facts in POLICY.items():
            self.assertTrue(facts["source"].startswith("https://"), provider)


if __name__ == "__main__":
    unittest.main()
