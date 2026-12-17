"""Operator-only setup. No Azure access except the explicit, one-shot prepay command."""

import argparse
import hmac
import json
import os
from pathlib import Path
import re
import secrets
from time import time
from urllib.parse import parse_qs
from uuid import UUID

from .hosted import OUTPUT


def bootstrap(world):
    config = {"world": f"minecraft:{UUID(world)}", "token": secrets.token_urlsafe(32),
              "signing": secrets.token_urlsafe(32)}
    return {"CROSSING_HOSTED": json.dumps(config), "CROSSING_MODEL": "off"}


def prepay(store, config, other_cents, pilot_cents, end):
    """Reserve the entire allowance with one conditional write to the actual Atlas meter."""
    from simulator import budget
    from simulator.definitions import unique_fields

    start = int(time() * 1000)
    now = budget.month()
    if not (0 < other_cents < 800 and 0 < pilot_cents <= 800 - other_cents
            and start + 60_000 < end <= start + 7 * 86_400_000):
        raise ValueError
    template = json.loads(OUTPUT.read_text())
    maximum = budget.cost(16384, template["request"]["max_completion_tokens"])
    if maximum != template["max_nusd"]:
        raise ValueError
    count = pilot_cents * (budget.USD // 100) // maximum
    meter = budget.MonthlyBudget(store, os.environ["OWS_FOUNDRY_BUDGET_USD"])
    raw, tag = store.read(budget.KEY, 256)
    state = json.loads(raw, object_pairs_hook=unique_fields)
    # Do not create, rotate, repair or reset the shared ledger. No refund on ambiguity.
    if (not tag or not isinstance(state, dict) or set(state) != {"month", "spent_nusd"}
            or state["month"] != now or type(state["spent_nusd"]) is not int
            or not 0 <= state["spent_nusd"] <= meter.limit - count * maximum):
        raise ValueError
    grant = dict(world=config["world"], month=now, start=start, end=end, calls=count,
                 max_nusd=maximum, origin=os.environ["CROSSING_FOUNDRY_ENDPOINT"],
                 deployment=os.environ["CROSSING_FOUNDRY_DEPLOYMENT"],
                 key=os.environ["CROSSING_FOUNDRY_KEY"])
    if (not re.fullmatch(r"https://[a-z0-9][a-z0-9-]{1,62}\.openai\.azure\.com", grant["origin"])
            or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", grant["deployment"])
            or not re.fullmatch(r"[!-~]{16,256}", grant["key"])):
        raise ValueError
    payload = json.dumps(grant, separators=(",", ":"))
    signature = hmac.digest(config["signing"].encode(), payload.encode(), "sha256").hex()
    if budget.month() != now or not store.put(
            budget.KEY, budget.encode(now, state["spent_nusd"] + count * maximum), etag=tag):
        raise ValueError
    return {"CROSSING_MODEL": json.dumps({"payload": payload, "signature": signature})}


def setup(checkpoint, paper, guidance):
    save = json.loads(checkpoint.read_text())
    end = save["end"]
    if (type(end) is not int or end <= time() * 1000 or save["state"].get("modelOff")
            or save["state"].get("paused")):
        raise ValueError
    result = bootstrap(save["world"])
    config = json.loads(result["CROSSING_HOSTED"])
    config["end"] = end
    if guidance:
        notes = json.loads(guidance.read_text())
        for actor, note in notes.items():
            if (actor not in ("juniper", "mei", "okafor", "tasha", "norm")
                    or not isinstance(note, str) or not note.isprintable() or not 1 <= len(note) <= 280):
                raise ValueError
        config["guidance"] = {config["world"]: notes}
    result["CROSSING_HOSTED"] = json.dumps(config)
    with private_file(paper) as out:
        out.write('local-decisions: false\nhosted-decisions: true\ndecision-token: "' + config["token"] + '"\n')
    return result


def private_file(path):
    if path.resolve().is_relative_to(Path(__file__).resolve().parents[1]):
        raise ValueError
    return os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    action = parser.add_subparsers(dest="action", required=True)
    init = action.add_parser("setup")
    init.add_argument("--checkpoint", type=Path, required=True)
    init.add_argument("--paper", type=Path, required=True)
    init.add_argument("--guidance", type=Path)
    paid = action.add_parser("prepay")
    paid.add_argument("--setup", type=Path, required=True)
    paid.add_argument("--other-cents", type=int, required=True)
    paid.add_argument("--pilot-cents", type=int, required=True)
    paid.add_argument("--approved", action="store_true", required=True)
    args = parser.parse_args()
    with private_file(args.output) as out:
        if args.action == "setup":
            result = setup(args.checkpoint, args.paper, args.guidance)
        else:
            from simulator.blob import AzureBlobs
            config = json.loads(json.loads(args.setup.read_text())["CROSSING_HOSTED"])
            sas = os.environ["CROSSING_BUDGET_SAS"].removeprefix("?")
            params = parse_qs(sas)
            if params.get("sr") != ["b"] or params.get("sp") != ["rw"] or params.get("spr") != ["https"]:
                raise ValueError
            store = AzureBlobs(os.environ["OWS_AZURE_CONTAINER_URL"], sas)
            result = prepay(store, config, args.other_cents, args.pilot_cents, config["end"])
        json.dump(result, out)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("No usable grant. Check private settings and ledger before retrying; "
                         "a failed write may have reserved the full amount.") from None
