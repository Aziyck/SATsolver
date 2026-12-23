"""
Sweep lists and ranges ("10, 20; 30", "1..30", "0.1..0.5:0.1") are parsed on
the server (parse_number_list) and in the form (parseNumberList in
frontend/src/lib/params.ts). The cases in tests/fixtures/number_list_cases.json
are run by this file and by frontend/src/lib/params.test.ts, so the form never
accepts what the server refuses (audit item A23).
"""

import json
import unittest
from pathlib import Path

from sat_core.params import MAX_SWEEP_VALUES, parse_number_list

SHARED = json.loads((Path(__file__).parent / "fixtures" / "number_list_cases.json").read_text(encoding="utf-8"))

# The words of each error kind in the server's message.
KIND_WORDS = {
    "ends before it starts": "ends before it starts",
    "positive step": "needs a positive step",
    "not a whole number": "is not a whole number",
    "not a number": "is not a number",
    "too many values": "too many values",
}


class NumberListAgreementTests(unittest.TestCase):
    def test_every_shared_case(self):
        for case in SHARED["cases"]:
            with self.subTest(text=case["text"], integer=case["integer"]):
                if "error" in case and case["error"] == "empty":
                    # The server's caller refuses an empty list ("needs at least one value").
                    self.assertEqual(parse_number_list(case["text"], case["integer"]), [])
                elif "error" in case:
                    with self.assertRaisesRegex(ValueError, KIND_WORDS[case["error"]]):
                        parse_number_list(case["text"], case["integer"])
                elif "texts" in case:  # numbers a browser cannot read from JSON exactly
                    self.assertEqual([str(value) for value in parse_number_list(case["text"], case["integer"])], case["texts"])
                elif "count" in case:
                    self.assertEqual(len(parse_number_list(case["text"], case["integer"])), case["count"])
                else:
                    self.assertEqual(parse_number_list(case["text"], case["integer"]), case["values"])

    def test_the_fixture_has_a_case_one_past_the_limit(self):
        self.assertEqual(MAX_SWEEP_VALUES, 10_000)
        self.assertIn(f"1..{MAX_SWEEP_VALUES + 1}", [case["text"] for case in SHARED["cases"]])


if __name__ == "__main__":
    unittest.main()
