# open-world-simulator

One bounded decision policy, two environments: [Millbrook Crossing](minecraft/README.md)
and a tiny custom ridge settlement, [Beacon](world_adapter/beacon.py). Both run offline.

For the managed Paper pilot, follow [hosted intelligence activation](minecraft/HOSTED.md).
The plugin can use the existing Crossing Worker over HTTPS; no Python on PebbleHost.

## Reproduce locally

From the repository root with Python 3.10+, JDK 21 and Maven 3.9+:

```sh
python3 -B -m world_adapter.beacon
python3 -B -m unittest discover -v
(cd minecraft && mvn clean package)
```

Beacon tries to build, finds a blocked route, maps it, builds, then asks Vulcan to
decide maintenance. Maven's loopback test runs one Python policy for Beacon and the
real Java Crossing state machine on a simulated site. A deterministic selector scouts
before work, sees verified blocked-path feedback, and hands the survey to Mei. No
game login, hosting service, GPU, model download or paid API is needed.

### Optional: use the actual Atlas selector

The selector lives on [the Atlas branch](https://github.com/hi-im-mike/open-world-simulator/pull/2),
not on main. Put a trusted read-only snapshot on Python's import path without switching
branches, starting Atlas, or importing a save:

```sh
git fetch origin cursor/millbrook-atlas-9b4b
snapshot=$(mktemp -d)/atlas.zip
git archive --format=zip -o "$snapshot" 1e2b3a533a996c922ea417dbff537012fe731188 simulator ':(exclude)simulator/web'
export PYTHONPATH="$snapshot"
python3 -B -m unittest discover -v
(cd minecraft && mvn test)
```

This enables additional tests for the original Ollama and Foundry selectors with
fake transports and the prepaid meter. The loopback test runs Atlas' `ollama.select` with deterministic
model replies. To use an already installed, Atlas-supported **local** Ollama model,
run `python3 -B -m world_adapter.beacon --atlas-local` or add `--atlas-local` to the
sidecar command below. No model is installed automatically. With the snapshot present,
`OWS_MODEL=off`, a missing model, or an unavailable local service all fall back to rules.

## Decision boundary

- The environment supplies an immutable observation, ordered legal choices and its
  actor's last verified outcomes. The first choice is its safe rule. `Policy.decide`
  adapts Atlas' `live._view` and `predict`/`tick` menu path: persona, goal, location,
  energy, task, feedback and labels go to the existing callable, not a new model prompt.
  Council petitions use the god's name and domain and exclude private inspiration.
- Only a matching menu index or action dictionary becomes an intent. Model explanations,
  thoughts and extra effects never become journals or executable input. The environment
  checks the world, version, actor and menu again, performs the operation, and records
  the actual result. It owns all memory; no shared history database or Atlas API.
- Offers with only one choice bypass inference. Busy, invalid, failed or late selections
  use rules. One selector call at a time; after two seconds the caller stops waiting,
  and a still-running provider blocks new inference, not simulation.

## Alternative: loopback on a private Crossing host

Follow [the pilot preflight](minecraft/README.md) first. Leave `local-decisions` false
unless the host supports a private Python process on the **same trusted machine**.
Use the UUID in the existing private checkpoint's `world` field. Never edit that UUID.

1. Provision the same new random 32-byte base64url token (no padding) privately as
   `CROSSING_DECISION_TOKEN` in both process environments. Never reuse the publisher
   token. Optionally set `CROSSING_GUIDANCE` **only on the Python process** as a JSON
   object of world ID → actor ID → short suggestion (1–280 characters). Suggestions
   persist until restart, are scoped to that exact pair and go only to the chosen
   selector. Neither guidance nor secrets belong in arguments, logs or source control.
2. From this root run `python3 -B -m world_adapter.server --world minecraft:<uuid>`
   (substitute the actual UUID). Without `--atlas-local` it uses the ordered rules.
   It accepts only that world, via authenticated `POST /decide` on `127.0.0.1:8798`.
   Never expose or proxy the port. The JSON observation goes out; the only accepted
   reply is exactly `world version actor choice` separated by single spaces.
3. While Paper is stopped, set `local-decisions: true` and restart. Decisions do not
   require the web publisher. Java polls asynchronously, falls back to ordinary work
   within three seconds plus a tick interval, and discards replies after commands or
   changed observations. Disable via config and restart; the existing owner `model-off`
   command also latches rules-only in the checkpoint for the rest of the pilot.

Crossing offers work or one same-bank scouting trip at job boundaries, and at most
one elective handoff per blocked transferable job. Retries retain their limit.
Navigation, verification, block edits, stock, holds and the construction sequence
remain local. Energy is a fixed placeholder in Crossing. Only the last three results
per actor are retained in its world checkpoint. No model-generated public text.

Deferred: modifying the live Atlas runner, full Atlas missions/economy or creative
authoring. Hosted inference is separately gated and off by default.
The Python `Policy(selector=...)` accepts an already constructed Atlas Foundry callable
for integration testing; neither entry point configures cloud credentials or billing.
Headless verification does not replace a private Paper/Citizens compatibility trial.