"""qkd-meter: usage, SLA and billing for quantum keys delivered over ETSI GS QKD 014."""
import argparse, json, sys
from .core import parse_line, meter, sla, invoice


def main(argv=None):
    ap = argparse.ArgumentParser(prog="qkd-meter", description=__doc__)
    ap.add_argument("logs", nargs="+", help="JSONL or combined access logs")
    ap.add_argument("--tariff", help="tariff JSON for invoicing")
    ap.add_argument("--default-size", type=int, default=256, help="key size in bits when the request omits size")
    ap.add_argument("--availability", type=float, default=0.999)
    ap.add_argument("--p95-ms", type=float, default=100.0)
    ap.add_argument("--max-orphans", type=int, default=None, help="exit 1 if any pair has more orphaned keys")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    recs, skipped = [], 0
    try:
        for p in a.logs:
            with open(p) as f:
                for line in f:
                    r = parse_line(line, a.default_size)
                    if r: recs.append(r)
                    elif line.strip(): skipped += 1
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr); return 2
    u, s = meter(recs), sla(recs, a.availability, a.p95_ms)
    inv = invoice(u, json.load(open(a.tariff)), s) if a.tariff else None
    if a.json:
        print(json.dumps({"usage": u, "sla": s, "invoice": inv, "skipped_lines": skipped}, indent=2))
    else:
        print(f"{len(recs)} key API calls ({skipped} other lines skipped)")
        for pair, x in u.items():
            print(f"  {pair:<28} issued {x['keys_issued']:>7} keys ({x['bits_issued'] / 1e6:.3f} Mbit), "
                  f"retrieved {x['keys_retrieved']:>7}, orphaned {x['orphan_keys']}, failed calls {x['failed']}")
        print(f"SLA: availability {s['availability']:.4%} (target {s['target_availability']:.2%}), "
              f"p95 {s['p95_latency_ms']:.1f} ms (target {s['target_p95_ms']:.0f}) -> {'MET' if s['met'] else 'MISSED'}")
        if inv:
            for c, L in inv.items():
                print(f"  invoice {c:<20} {L['keys']:>8} keys  {L['amount']:>12,.2f}  credit {L['credit']:>9,.2f}  total {L['total']:>12,.2f}")
    if a.max_orphans is not None and any(x["orphan_keys"] > a.max_orphans for x in u.values()):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
