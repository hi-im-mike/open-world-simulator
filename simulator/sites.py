"""Optional work-to-site adapter. No viewer, engine, storage or rendering imports."""


def choices(memory, previous):
    """Only new evidence earns a revision; retain only the latest check-in per person."""
    sources = sorted(m[k] for m in memory.values() for k in ("heard", "helped", "checked") if k in m)
    if not sources or (previous and sources == previous["sources"]):
        return []
    board = ["open", "kept"] if any("helped" not in m for m in memory.values()) else ["kept"]
    if any("checked" in m for m in memory.values()):
        board.append("visits")
    return [
        {"type": "publish", "title": "Promises board", "theme": "pine",
         "sections": board, "sources": sources},
        {"type": "publish", "title": "Field notes", "theme": "berry",
         "sections": ["lessons"], "sources": sources},
    ]


def build(author, people, memory, action):
    """Freeze only the fields selected by an already authorized publishing action."""
    headings = {"open": "Still to do", "kept": "Promises kept", "lessons": "What I heard",
                "visits": "Follow-up visits"}
    sections = []
    for kind in action["sections"]:
        items = []
        for key, entry in memory.items():
            if kind == "visits" and "checked" in entry:
                text, source = f"Checked in {entry['checks']} time(s) about this promise.", entry["checked"]
            elif kind == "lessons":
                text, source = entry["lesson"], entry["heard"]
            elif kind == "kept" and "helped" in entry:
                text, source = entry["outcome"], entry["helped"]
            elif kind == "open" and "helped" not in entry:
                text, source = entry["request"], entry["heard"]
            else:
                continue
            items.append({"name": people[key]["name"], "text": text, "source": source})
        if items:
            sections.append({"heading": headings[kind], "items": items})
    return {"title": action["title"], "theme": action["theme"], "author": author,
            "sections": sections}
