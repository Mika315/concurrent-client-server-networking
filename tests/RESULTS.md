# Local validation results

Run with Python 3 on a Linux loopback test environment, after the Vaad
submission consolidation.

| Check | Result |
| --- | --- |
| Unit and integration suite | 45 passed; about 20 seconds |
| 20 concurrent Terminals | All 20 completed; 10 matching pairs, 4 concurrent HTTP calls; about 4.5 s |
| Idle CPU sample (3 s) | 0.021% process CPU locally (threshold: 1%) |
| Protocol compatibility | Independent expected-byte and external-peer emulation tests passed; actual other teams not tested |
| Invalid offers and cookie | Exact-length offers enforced; wrong cookies rejected for all three messages |
| UDP reuse | Two listeners on the same port both received a loopback broadcast |
| Broken TCP packet | Depot stayed running |
| HTTP failures | Status/body/header handling, Retry-After, retry budget, and both-client 0xF tests passed |
| Accept loop | Transient failure waits; fatal failure exits |
| Lab tcpdump / actual Overseer | Not tested |

Reproduce from the repository root:

```bash
python3 -m unittest discover -s tests -v
python3 -m tests.measure_idle
```

The concurrency suite uses a local fake HTTP service. HTTP error and recovery
scenarios are simulated using mocks. The CPU measurement is a short local
observation of a Depot and waiting test client and does not substitute for
the course lab measurement. A disconnect after a complete petition may still
leave it eligible for pairing; failed verdict delivery is isolated.
