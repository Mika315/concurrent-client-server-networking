# The best Vaad in the world!

This directory contains the files needed to run the hackathon project.
Python 3, standard library only. No testing modules or external dependencies
are needed in the submission.

## Run

In the course lab, open two or more terminals in this directory:

```bash
python3 depot.py
python3 terminal.py
python3 terminal.py
```

The default Depot name is "The best Vaad in the world!" and the default
Overseer is http://172.30.0.1:8000. Use `--depot "The best Vaad in the world!"`
on the Terminal to select our Depot specifically. Without it, the Terminal
accepts the first valid offer from any compatible Depot.

The Depot defaults to four concurrent adjudications and accepts new clients
while these run. It broadcasts offers once per second and waits 30 seconds
for a real rival, using worst-petition.txt for a fallback if necessary.
To use a different Overseer for a local test, pass
`--overseer http://127.0.0.1:8000` to depot.py.

## Files

- depot.py: server, shared waiting list, concurrency, and integrated HTTP client.
- terminal.py: UDP discovery and TCP communication.
- protocol.py: the shared wire format; magic cookie 0xABCDDCBA.
- ui.py: the group-chat interface: messages, input validation, animations and
  statistics. Animations need a window of at least 72x24.
- UI_OLD.py: the previous interface design, not used by the program.
- best-petition.txt: a demonstration petition (paste into the Terminal).
- worst-petition.txt: fallback rival petition, automatically read by the Depot.

The testing tools are not part of this directory. Actual lab tcpdump and
cross-team compatibility should be verified before final submission.
