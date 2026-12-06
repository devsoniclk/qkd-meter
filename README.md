# qkd-meter

Metering, SLA and billing for quantum keys sold as a service.

ETSI GS QKD 014 is the common REST API for handing QKD keys to applications: a master application fetches keys with `enc_keys`, its partner fetches the same keys with `dec_keys`. The standard does not cover what an operator selling keys needs: who used how many key bits, whether the service met its SLA, what to invoice, and which keys one side took that the other never collected.

qkd-meter reads your KME or gateway logs (JSON lines, or nginx/Apache combined logs with the caller's SAE ID in the user field) and produces:

* usage per master to slave SAE pair: requests, keys, bits issued and retrieved
* orphaned keys: issued but never retrieved, a security and accounting signal
* SLA: availability counting server failures (including 503 key exhaustion), p95 and p99 latency
* invoices from a tariff (monthly per pair, per key, per Mbit) with SLA credits

```
qkd-meter examples/kme.jsonl --tariff examples/tariff.json
qkd-meter access.log --default-size 256 --max-orphans 0      # CI or cron alert
```

**The example tariff is a placeholder.** The SLA is service-wide: credits apply to every customer when it is missed.

## Related work

Open source ETSI 014 clients and mock servers exist (for example etsi014-client and etsi-qkd-rest). We found no tool for metering or billing key delivery.

MIT licensed. No dependencies.
