# Local validation results

Run in Python 3 using a loopback test environment.

| Check | Result |
| --- | --- |
| Unit and integration suite | 28 passed; 14.325 seconds |
| 20 concurrent Terminals | All 20 completed; 10 matching pairs, 4 concurrent HTTP calls; about 4.5 s |
| Idle CPU sample (3 s) | 0.041% process CPU locally |
| Protocol compatibility | Independent expected-byte checks passed; other teams not tested |
| Broken TCP packet | Depot stayed running |
| HTTP failures | Status/body/header handling and retry-policy tests passed |
| Lab tcpdump / actual Overseer | Not tested |

Reproduce:

```bash
python3 -m unittest discover -s tests -v
python3 -m tests.measure_idle
```

The concurrency suite uses a local fake HTTP service. HTTP error and recovery scenarios are simulated using mocks. The idle measurement is a short local observation of the Depot and a waiting test client and does not substitute for the course lab measurement.
