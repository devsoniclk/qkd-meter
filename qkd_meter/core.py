"""Meter key delivery through the ETSI GS QKD 014 REST API.

ETSI GS QKD 014 (v1.1.1) defines three calls on a Key Management Entity (KME):
  GET  /api/v1/keys/{slave_SAE_ID}/status
  GET|POST /api/v1/keys/{slave_SAE_ID}/enc_keys   (master SAE asks for `number` keys of `size` bits)
  GET|POST /api/v1/keys/{master_SAE_ID}/dec_keys  (slave SAE retrieves the same keys by key_ID)
Operators selling keys as a service need what the standard does not define:
who used how many key bits, whether the service met its SLA, what to bill, and
which keys were handed to one end but never collected by the other.

Input is JSON lines written by your KME or API gateway, or nginx/Apache combined
log lines (the SAE ID of the caller comes from the TLS client certificate, so put
it in the remote user field).
"""
import json, re
from collections import defaultdict
from urllib.parse import urlparse, parse_qs

PATH = re.compile(r"^/api/v1/keys/(?P<sae>[^/]+)/(?P<op>enc_keys|dec_keys|status)$")
COMBINED = re.compile(r'^(?P<ip>\S+) \S+ (?P<user>\S+) \[(?P<ts>[^\]]+)\] "(?P<method>\S+) (?P<url>\S+) [^"]*" (?P<code>\d{3}) (?P<bytes>\S+)'
                      r'(?: "[^"]*" "[^"]*")?(?: (?P<rt>[\d.]+))?')
DEFAULT_SIZE = 256   # ETSI 014: KME default key size is implementation specific; set per KME with --default-size


def parse_line(line, default_size=DEFAULT_SIZE):
    line = line.strip()
    if not line:
        return None
    if line.startswith("{"):
        r = json.loads(line)
        u = urlparse(r.get("path", ""))
        m = PATH.match(u.path)
        if not m:
            return None
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        n = int(r.get("number", q.get("number", 1)))
        return {"ts": r.get("ts"), "caller": r.get("caller"), "target": m["sae"], "op": m["op"],
                "number": n if m["op"] == "enc_keys" else len(r.get("key_ids", [])) or n,
                "size": int(r.get("size", q.get("size", default_size))), "code": int(r.get("status", 200)),
                "latency_ms": float(r.get("latency_ms", 0)), "key_ids": r.get("key_ids", [])}
    m = COMBINED.match(line)
    if not m:
        return None
    u = urlparse(m["url"])
    pm = PATH.match(u.path)
    if not pm:
        return None
    q = {k: v[0] for k, v in parse_qs(u.query).items()}
    return {"ts": m["ts"], "caller": m["user"], "target": pm["sae"], "op": pm["op"],
            "number": int(q.get("number", 1)), "size": int(q.get("size", default_size)),
            "code": int(m["code"]), "latency_ms": float(m["rt"]) * 1000 if m["rt"] else 0.0, "key_ids": []}


def meter(records):
    """Usage per directed SAE pair (master -> slave)."""
    use = defaultdict(lambda: {"enc_requests": 0, "keys_issued": 0, "bits_issued": 0,
                               "dec_requests": 0, "keys_retrieved": 0, "bits_retrieved": 0,
                               "issued_ids": set(), "retrieved_ids": set(), "failed": 0})
    for r in records:
        if r["op"] == "status":
            continue
        pair = (r["caller"], r["target"]) if r["op"] == "enc_keys" else (r["target"], r["caller"])
        u = use[pair]
        if r["code"] >= 400:
            u["failed"] += 1
            continue
        if r["op"] == "enc_keys":
            u["enc_requests"] += 1; u["keys_issued"] += r["number"]; u["bits_issued"] += r["number"] * r["size"]
            u["issued_ids"].update(r["key_ids"])
        else:
            u["dec_requests"] += 1; u["keys_retrieved"] += r["number"]; u["bits_retrieved"] += r["number"] * r["size"]
            u["retrieved_ids"].update(r["key_ids"])
    out = {}
    for (m, s), u in use.items():
        orphans = sorted(u["issued_ids"] - u["retrieved_ids"]) if u["issued_ids"] else None
        out[f"{m}->{s}"] = {k: v for k, v in u.items() if not k.endswith("_ids")}
        out[f"{m}->{s}"]["orphan_keys"] = (len(orphans) if orphans is not None
                                           else max(0, u["keys_issued"] - u["keys_retrieved"]))
        out[f"{m}->{s}"]["orphan_ids_sample"] = (orphans or [])[:5]
    return out


def _pct(xs, p):
    if not xs:
        return 0.0
    xs = sorted(xs)
    k = max(0, min(len(xs) - 1, int(round(p * (len(xs) - 1)))))
    return xs[k]


def sla(records, target_availability=0.999, p95_ms=100.0):
    """Availability counts server-side failures only (5xx, including 503 key exhaustion)."""
    reqs = [r for r in records if r["op"] in ("enc_keys", "dec_keys")]
    server_fail = sum(1 for r in reqs if r["code"] >= 500)
    client_err = sum(1 for r in reqs if 400 <= r["code"] < 500)
    lat = [r["latency_ms"] for r in reqs if r["code"] < 400 and r["latency_ms"]]
    avail = 1 - server_fail / len(reqs) if reqs else 1.0
    p95 = _pct(lat, 0.95)
    return {"requests": len(reqs), "server_failures": server_fail, "client_errors": client_err,
            "availability": avail, "p95_latency_ms": p95, "p99_latency_ms": _pct(lat, 0.99),
            "met": avail >= target_availability and p95 <= p95_ms,
            "target_availability": target_availability, "target_p95_ms": p95_ms}


def invoice(usage, tariff, sla_report=None):
    """tariff: {"currency", "customers": {sae: customer}, "per_mbit": x, "per_key": y,
    "pair_monthly": z, "sla_credit_pct": c}. Bills the master SAE's customer for keys issued."""
    cust = tariff.get("customers", {})
    lines = defaultdict(lambda: {"pairs": 0, "keys": 0, "mbit": 0.0, "amount": 0.0})
    for pair, u in usage.items():
        master = pair.split("->")[0]
        c = cust.get(master, f"unmapped:{master}")
        L = lines[c]
        L["pairs"] += 1; L["keys"] += u["keys_issued"]; L["mbit"] += u["bits_issued"] / 1e6
        L["amount"] += (tariff.get("pair_monthly", 0) + u["keys_issued"] * tariff.get("per_key", 0)
                        + u["bits_issued"] / 1e6 * tariff.get("per_mbit", 0))
    credit = tariff.get("sla_credit_pct", 0) if (sla_report and not sla_report["met"]) else 0
    for L in lines.values():
        L["amount"] = round(L["amount"], 2); L["mbit"] = round(L["mbit"], 6)
        L["credit"] = round(L["amount"] * credit / 100, 2)
        L["total"] = round(L["amount"] - L["credit"], 2)
    return dict(lines)
