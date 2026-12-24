"""assets/notice-policy.json is the checked source for notice rules. The deals
page, speed pages and pre-renderer keep their own copies, so make sure they agree."""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
POLICY = json.loads((ROOT / "assets/notice-policy.json").read_text(encoding="utf-8"))


def key(rule):
    return "contract" if rule.get("contract") else f"{rule['days']}_days" if rule["days"] else "none"


class NoticePolicyTests(unittest.TestCase):
    def test_copies_match(self):
        hub = (ROOT / "deals/index.html").read_text(encoding="utf-8")
        hub = hub[hub.index("var PROVIDER_METADATA"):hub.index("var MOBILE_PROVIDER_METADATA")]
        speed = (ROOT / "assets/speed-tier.js").read_text(encoding="utf-8")
        pre = (ROOT / "scripts/prerender.py").read_text(encoding="utf-8")
        for provider, rule in POLICY.items():
            want, name = key(rule), re.escape(provider)
            block = re.search(rf"'{name}': {{(.*?)\n    }}", hub, re.S)
            self.assertIsNotNone(block, provider)
            self.assertIn(f"notice: '{want}'", block.group(1), provider)
            self.assertIn(rule["source"], block.group(1), provider)
            for text, pattern in ((speed, rf"'{name}': {{ cgnat: '\w+', notice: '(\w+)'"),
                                  (pre, rf"'{name}': {{'cgnat': '\w+', 'notice': '(\w+)'")):
                if m := re.search(pattern, text):
                    self.assertEqual(m.group(1), want, provider)

    def test_every_rule_has_a_source(self):
        for provider, rule in POLICY.items():
            self.assertTrue(rule["source"].startswith("https://"), provider)
            self.assertIn(rule["payTo"], (None, "day", "month"), provider)


if __name__ == "__main__":
    unittest.main()
