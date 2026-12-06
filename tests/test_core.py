import json, os, unittest
from qkd_meter.core import parse_line, meter, sla, invoice
EX = os.path.join(os.path.dirname(__file__), "..", "examples")


def load():
    return [r for r in (parse_line(l) for l in open(os.path.join(EX, "kme.jsonl"))) if r]


class T(unittest.TestCase):
    def test_parse_combined(self):
        line = '10.0.0.1 - SAE-X [01/Nov/2026:10:00:00 +0000] "GET /api/v1/keys/SAE-Y/enc_keys?number=3&size=128 HTTP/1.1" 200 512 "-" "curl" 0.015'
        r = parse_line(line)
        self.assertEqual((r["caller"], r["target"], r["op"], r["number"], r["size"], r["code"]), ("SAE-X", "SAE-Y", "enc_keys", 3, 128, 200))
        self.assertAlmostEqual(r["latency_ms"], 15)
        self.assertIsNone(parse_line('1.1.1.1 - - [x] "GET /health HTTP/1.1" 200 1'))

    def test_meter_pairs_and_orphans(self):
        u = meter(load())
        a = u["SAE-BANK-A->SAE-DC-B"]
        self.assertEqual((a["keys_issued"], a["keys_retrieved"], a["orphan_keys"], a["failed"]), (3, 2, 1, 1))
        self.assertEqual(a["orphan_ids_sample"], ["k3"])
        g = u["SAE-GOV-C->SAE-DC-B"]
        self.assertEqual((g["bits_issued"], g["orphan_keys"]), (5120, 0))

    def test_sla(self):
        s = sla(load(), 0.999, 100)
        self.assertEqual((s["requests"], s["server_failures"]), (6, 1))
        self.assertFalse(s["met"])

    def test_invoice_with_credit(self):
        recs = load(); u = meter(recs); s = sla(recs)
        inv = invoice(u, json.load(open(os.path.join(EX, "tariff.json"))), s)
        b = inv["bank-a"]
        self.assertAlmostEqual(b["amount"], 500 + 3 * 0.01 + 768 / 1e6 * 20, places=2)
        self.assertAlmostEqual(b["credit"], round(b["amount"] * 0.1, 2))


if __name__ == "__main__":
    unittest.main()
