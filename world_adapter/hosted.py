"""Build the edge menu template from Atlas without starting a service or calling a model."""

import json
from pathlib import Path
from unittest.mock import patch

from . import Choice, Observation, Outcome, Policy

OUTPUT = Path(__file__).resolve().parents[1] / "minecraft/edge/atlas-menu.json"


def template():
    from simulator import atlas, budget, foundry

    # Exercise exactly the inspired, menu-only path. Parameterize the context and index
    # enum in the Worker; keep the instruction, framing and constrained schema verbatim.
    obs = Observation("fixture", 1, "actor", "name", "role", "goal", "location", 5, "{task}",
                      (Choice("work", "work"), Choice("explore", "explore")),
                      (Outcome("{key}", "{result}"),))
    with patch.object(foundry, "HTTPSConnection") as connection:
        connection.return_value.getresponse.return_value.status = 503
        policy = Policy(foundry.Foundry("https://fixture.openai.azure.com", "gpt-5.4-nano", "fixture"),
                        guidance={("fixture", "actor"): "fixture"})
        policy.decide(obs)
        body = json.loads(connection.return_value.request.call_args.args[2])
    context = json.loads(body["messages"][1]["content"])
    body["messages"][1]["content"] = ""
    if body["response_format"]["json_schema"]["schema"]["required"] != ["choice"]:
        raise ValueError("Only a menu index is allowed")
    return {"request": body, "history": context["task"].replace("{key}: {result}", "{recent}"),
            "domains": atlas.GODS, "max_nusd": budget.cost(16384, body["max_completion_tokens"])}


if __name__ == "__main__":
    OUTPUT.write_text(json.dumps(template(), indent=2) + "\n")
