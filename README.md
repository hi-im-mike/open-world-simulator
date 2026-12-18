# open-world-simulator

Millbrook's live Python service drives the Atlas and an optional [Minecraft
environment](minecraft/README.md). Paper owns the existing world. Minecraft
reads the live roster and memories; it never writes back into Atlas history.
The Python runtime and regression suite come from [Atlas at 1e2b3a5](https://github.com/hi-im-mike/open-world-simulator/tree/1e2b3a533a996c922ea417dbff537012fe731188).

## Reproduce locally

From the repository root with Python 3.11+, Node 22.24+, JDK 21 and Maven:

```sh
python3 -B -m unittest discover -v
node --test test_terrain.mjs test_town_text.mjs
(cd cloudflare && npm ci && npm run typecheck && npm test)
(cd minecraft/edge && npm ci && npm test)
(cd minecraft && mvn clean package)
```

These tests use simulated sites and provider responses. They do **not** prove a
live decision or a successful render. [Beacon](world_adapter/beacon.py) is a
separate offline adapter example, not part of Paper or the production deployment.

## Decision boundary

- The environment supplies an immutable observation, ordered legal choices and its
  actor's last verified outcomes. The first choice is its safe rule. `Policy.decide`
  adapts Atlas' `live._view` and `predict`/`tick` menu path: persona, goal, location,
  energy, task, feedback and labels go to the existing callable, not a new model prompt.
  Council petitions use the god's name and domain and exclude private inspiration.
- Only a matching menu index or action dictionary becomes an intent. Model explanations,
  thoughts and extra effects never become journals or executable input. The environment
  checks the world, version, actor and menu again, performs the operation, and records
  the actual result. An accepted outcome advances only its world's memory.
- Offers with only one choice bypass inference. Busy, invalid, failed or late selections
  use rules. Each Minecraft explorer has a separate `Policy`, clock, pending
  intent and outcome receipt. Provider requests reserve against both the
  Minecraft sublimit and Atlas's shared meter before any paid call.

See [the operator checklist](minecraft/README.md) for activation and rollback,
[Azure storage](AZURE.md) for Atlas persistence, and [Cloudflare](cloudflare/README.md)
for the private container and Access boundary.