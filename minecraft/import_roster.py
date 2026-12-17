"""One-time offline conversion of a reviewed spectator export. Never import private saves."""
import json
from pathlib import Path
import sys

ORDER = ["juniper", "mei", "okafor", "tasha", "norm"]


def profiles(data):
    if data["world"] != "millbrook-atlas" or data["order"] != ORDER:
        raise ValueError("Not the approved Millbrook cast")
    roster = data["agents"]
    return [
        # Norm's public color is null; assign a display accent, not a new persona.
        {"id": key, **{field: roster[key][field] for field in ("name", "role", "goal")},
         "color": roster[key]["color"] or "#9653ad"}
        for key in ORDER
    ]


if __name__ == "__main__":
    snapshot = json.loads(Path(sys.argv[1]).read_text(encoding="utf8"))
    out = Path(__file__).parent / "src/main/resources/cast.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(profiles(snapshot), indent=2, ensure_ascii=False) + "\n", encoding="utf8")
