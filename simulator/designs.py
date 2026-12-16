"""Bounded design language for objects agents invent.

A design is data: up to 24 named primitives with sizes, positions, a turn about one axis,
colours and optional cuts. There are no scripts, file paths or URLs. Coordinates are metres,
Y is up and the finished object is moved to stand on the ground, centred on its footprint.
The rules engine, never the mesh, decides what an object can be used for.
"""

import hashlib
import json
import math
import re


FUNCTIONS = {
    # Each function's verbs are fixed here; its size limit is width (x), height (y), depth (z).
    "shelf": {"verbs": ("stock", "collect"), "max": (3.0, 2.6, 1.6)},
    "table": {"verbs": ("repair",), "max": (3.2, 1.6, 2.2)},
    "bench": {"verbs": ("sit",), "max": (3.0, 1.4, 1.4)},
    "lamp": {"verbs": ("light",), "max": (1.4, 3.2, 1.4)},
    "sign": {"verbs": ("read",), "max": (2.4, 2.6, 1.0)},
    "toy": {"verbs": ("play",), "max": (0.9, 0.9, 0.9)},
}
SHAPES = {
    "box": ("size",),
    "cylinder": ("radius", "height"),
    "cone": ("radius", "top", "height"),
    "sphere": ("radius",),
}
MAX_PARTS, MAX_CUTS, MAX_COST = 24, 6, 36
CUT_COST = 3
PART_ID = re.compile(r"[a-z][a-z0-9-]{0,31}")
COLOR = re.compile(r"#[0-9a-fA-F]{6}")
FIELDS = {"id", "shape", "size", "radius", "top", "height", "at", "turn", "color", "cut"}


class DesignError(ValueError):
    """A specific, fixable reason a design was rejected."""


def _number(value, label, low, high):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise DesignError(f"{label} must be a number")
    if not low <= value <= high:
        raise DesignError(f"{label} must be between {low} and {high} (got {value:g})")
    return round(float(value), 3)


def _triple(value, label, low, high):
    if not isinstance(value, list) or len(value) != 3:
        raise DesignError(f"{label} must be a list of three numbers")
    return [_number(v, f"{label}[{i}]", low, high) for i, v in enumerate(value)]


def _part(raw, index):
    if not isinstance(raw, dict):
        raise DesignError(f"part {index + 1} must be an object")
    unknown = set(raw) - FIELDS
    if unknown:
        raise DesignError(f"part {index + 1} has unknown fields: {', '.join(sorted(unknown))}")
    pid = raw.get("id")
    if not isinstance(pid, str) or not PART_ID.fullmatch(pid):
        raise DesignError(f"part {index + 1} needs an id of lowercase letters, digits or hyphens")
    label = f"part '{pid}'"
    shape = raw.get("shape")
    if shape not in SHAPES:
        raise DesignError(f"{label}: shape must be one of {', '.join(SHAPES)}")
    for name in {"size", "radius", "top", "height"} - set(SHAPES[shape]):
        if name in raw:
            raise DesignError(f"{label}: a {shape} has no {name}")
    part = {"id": pid, "shape": shape}
    for name in SHAPES[shape]:
        if name not in raw:
            raise DesignError(f"{label}: a {shape} needs {name}")
        if name == "size":
            part["size"] = _triple(raw["size"], f"{label} size", 0.02, 3.2)
        elif name == "top":
            part["top"] = _number(raw["top"], f"{label} top", 0.0, 1.6)
        elif name == "height":
            part["height"] = _number(raw["height"], f"{label} height", 0.02, 3.2)
        else:
            part["radius"] = _number(raw["radius"], f"{label} radius", 0.01, 1.6)
    part["at"] = _triple(raw.get("at"), f"{label} at", -3.0, 3.0)
    turn = _triple(raw.get("turn", [0, 0, 0]), f"{label} turn", -180, 180)
    if sum(1 for v in turn if v) > 1:
        raise DesignError(f"{label}: turn about one axis only, for example [0, 45, 0]")
    part["turn"] = turn
    color = raw.get("color")
    if not isinstance(color, str) or not COLOR.fullmatch(color):
        raise DesignError(f"{label}: color must look like #a0522d")
    part["color"] = color.lower()
    cut = raw.get("cut", False)
    if type(cut) is not bool:
        raise DesignError(f"{label}: cut must be true or false")
    part["cut"] = cut
    return part


def half_extents(part):
    """Axis-aligned half extents of a part after its single-axis turn (conservative for round shapes)."""
    if part["shape"] == "box":
        h = [v / 2 for v in part["size"]]
    elif part["shape"] == "sphere":
        h = [part["radius"]] * 3
    else:
        r = max(part["radius"], part.get("top", 0))
        h = [r, part["height"] / 2, r]
    axis = next((i for i, v in enumerate(part["turn"]) if v), None)
    if axis is None:
        return h
    a = math.radians(part["turn"][axis])
    c, s = abs(math.cos(a)), abs(math.sin(a))
    i, j = [k for k in range(3) if k != axis]
    out = list(h)
    out[i] = c * h[i] + s * h[j]
    out[j] = s * h[i] + c * h[j]
    return out


def bounds(part):
    h = half_extents(part)
    return [part["at"][k] - h[k] for k in range(3)], [part["at"][k] + h[k] for k in range(3)]


def _overlap(a, b, slack=0.0):
    return all(a[0][k] <= b[1][k] + slack and b[0][k] <= a[1][k] + slack for k in range(3))


def canonical(design, function=None, *, limits=None):
    """Validate, then normalize so the object stands at y=0 centred on x/z. Raises DesignError."""
    if not isinstance(design, dict):
        raise DesignError("a design must be an object with name, function and parts")
    # size and footprint are derived; a canonical design passes through unchanged.
    unknown = set(design) - {"name", "function", "parts", "size", "footprint"}
    if unknown:
        raise DesignError(f"unknown design fields: {', '.join(sorted(unknown))}")
    name = design.get("name")
    if not isinstance(name, str) or not name.strip() or len(name) > 60:
        raise DesignError("name must be 1-60 characters")
    kind = design.get("function", function)
    if function is not None and kind != function:
        raise DesignError(f"this request needs a {function}, not a {kind}")
    # Atlas blueprints have their own build pads and do not grant village verbs.
    if kind not in FUNCTIONS and not (limits and kind in (
            "ferry", "mill", "exchange", "shelter", "waystation", "inn",
            "road", "bridge", "lighthouse", "festival-hall")):
        raise DesignError(f"function must be one of {', '.join(FUNCTIONS)}")
    raw_parts = design.get("parts")
    if not isinstance(raw_parts, list) or not 1 <= len(raw_parts) <= MAX_PARTS:
        raise DesignError(f"use 1-{MAX_PARTS} parts")
    parts = [_part(p, i) for i, p in enumerate(raw_parts)]
    ids = [p["id"] for p in parts]
    if len(set(ids)) != len(ids):
        raise DesignError("each part id must be unique")
    solids = [p for p in parts if not p["cut"]]
    cuts = [p for p in parts if p["cut"]]
    if not solids:
        raise DesignError("at least one part must be solid (cut: false)")
    if len(cuts) > MAX_CUTS:
        raise DesignError(f"use at most {MAX_CUTS} cuts")
    cost = len(solids) + CUT_COST * len(cuts)
    if cost > MAX_COST:
        raise DesignError(f"too complex: {cost} points of work, limit {MAX_COST} (each cut counts {CUT_COST})")

    boxes = {p["id"]: bounds(p) for p in parts}
    low = [min(boxes[p["id"]][0][k] for p in solids) for k in range(3)]
    high = [max(boxes[p["id"]][1][k] for p in solids) for k in range(3)]
    shift = [-(low[0] + high[0]) / 2, -low[1], -(low[2] + high[2]) / 2]
    for p in parts:
        p["at"] = [round(p["at"][k] + shift[k], 3) for k in range(3)]
    size = [round(high[k] - low[k], 3) for k in range(3)]
    limit = limits or FUNCTIONS[kind]["max"]
    for k, axis in enumerate(("wide", "tall", "deep")):
        if size[k] > limit[k]:
            raise DesignError(f"a {kind} can be at most {limit[k]} m {axis}; this one is {size[k]:g} m")

    boxes = {p["id"]: bounds(p) for p in parts}
    if len(solids) > 1:
        for p in solids:
            if not any(_overlap(boxes[p["id"]], boxes[q["id"]], 0.01) for q in solids if q is not p):
                raise DesignError(f"part '{p['id']}' floats on its own; make it touch another part")
    for p in cuts:
        if not any(_overlap(boxes[p["id"]], boxes[q["id"]]) for q in solids):
            raise DesignError(f"cut '{p['id']}' misses every solid part; move it so it overlaps one")
    return {
        "name": name.strip(), "function": kind, "parts": parts,
        "size": size, "footprint": [size[0], size[2]],
    }


def digest(design):
    return hashlib.sha256(json.dumps(design, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _sculta_part(part):
    # Design (x, y-up, z) is Sculta (x, -z, y); a turn keeps its sense under this proper rotation.
    if part["shape"] == "box":
        w, h, d = part["size"]
        prim = f"box({w:g}, {d:g}, {h:g})"
    elif part["shape"] == "cylinder":
        prim = f"cyl({part['radius']:g}, {part['height']:g}, segs=24)"
    elif part["shape"] == "cone":
        prim = f"cone({part['radius']:g}, {part['top']:g}, {part['height']:g})"
    else:
        prim = f"sphere({part['radius']:g})"
    rx, ry, rz = part["turn"]
    if rx:
        prim += f" | rot({rx:g}, 0, 0)"
    elif ry:
        prim += f" | rot(0, 0, {ry:g})"
    elif rz:
        prim += f" | rot(0, {-rz:g}, 0)"
    x, y, z = part["at"]
    return prim + f" | move({x:g}, {-z + 0:g}, {y:g})"


def to_sculta(design):
    """Compile a canonical design into a Sculta-Pipe scene of one named part per solid."""
    lines, names = [], {}
    boxes = {p["id"]: bounds(p) for p in design["parts"]}
    cuts = [p for p in design["parts"] if p["cut"]]
    for i, p in enumerate(cuts):
        names[p["id"]] = f"_cut{i}"
        lines.append(f"_cut{i} = {_sculta_part(p)}")
    solid = 0
    for p in design["parts"]:
        if p["cut"]:
            continue
        name = f"p{solid}"
        names[p["id"]] = name
        solid += 1
        r, g, b = (int(p["color"][k:k + 2], 16) / 255 for k in (1, 3, 5))
        expr = f"{name} = {_sculta_part(p)} | mat(\"{p['id']}\", color=({r:.3f}, {g:.3f}, {b:.3f}), roughness=0.7)"
        for c in cuts:
            if _overlap(boxes[p["id"]], boxes[c["id"]]):
                expr += f" | cut({names[c['id']]})"
        lines.append(expr)
    return "\n".join(lines) + "\n", {v: k for k, v in names.items()}


def schema():
    """JSON schema handed to a local model so its reply already has the right shape."""
    number = {"type": "number"}
    triple = {"type": "array", "items": number, "minItems": 3, "maxItems": 3}
    return {
        "type": "object",
        "properties": {
            "name": {"type": "string", "maxLength": 60},
            "parts": {"type": "array", "minItems": 1, "maxItems": MAX_PARTS, "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"}, "shape": {"type": "string", "enum": list(SHAPES)},
                    "size": triple, "radius": number, "top": number, "height": number,
                    "at": triple, "turn": triple, "color": {"type": "string"}, "cut": {"type": "boolean"},
                },
                "required": ["id", "shape", "at", "color"],
            }},
        },
        "required": ["name", "parts"],
    }


GUIDE = (
    "Design one object from parts. Units are metres; y is up and the ground is y=0. "
    "Shapes: box needs size [width, height, depth]; cylinder needs radius and height (upright); "
    "cone needs radius (bottom), top (top radius) and height; sphere needs radius. "
    "at is the part centre [x, y, z]. turn rotates in degrees about one axis only, e.g. [0, 0, 20]. "
    "color is #rrggbb. Set cut: true to carve a part out of the solids it overlaps. "
    f"Use at most {MAX_PARTS} parts and {MAX_CUTS} cuts. Every solid part must touch another."
)


class _Seed:
    """Deterministic variety from a text seed, so rules designs differ by maker and request."""

    def __init__(self, text):
        self.state = hashlib.sha256(text.encode()).digest()
        self.n = 0

    def unit(self):
        self.n += 1
        return hashlib.sha256(self.state + self.n.to_bytes(4, "big")).digest()[0] / 255

    def between(self, low, high):
        return round(low + (high - low) * self.unit(), 2)

    def pick(self, options):
        return options[min(int(self.unit() * len(options)), len(options) - 1)]


WOODS = ("#8b5a2b", "#a0693a", "#7a4b28", "#b07c4f", "#6e4a2f")
PAINTS = ("#a33930", "#27634f", "#2f5d8a", "#d49a2a", "#6d4c8f", "#3f7f7a")


def propose(function, seed, name=None):
    """A rules design when no local model is available. Always passes canonical()."""
    rnd = _Seed(f"{function}:{seed}")
    wood, trim = rnd.pick(WOODS), rnd.pick(PAINTS)
    parts = []

    def box(pid, size, at, color, **extra):
        parts.append({"id": pid, "shape": "box", "size": size, "at": at, "color": color, **extra})

    if function == "shelf":
        w, h, d = rnd.between(1.1, 1.8), rnd.between(1.3, 1.9), rnd.between(0.35, 0.5)
        box("left-side", [0.06, h, d], [-w / 2, h / 2, 0], wood)
        box("right-side", [0.06, h, d], [w / 2, h / 2, 0], wood)
        levels = 3 if h > 1.55 else 2
        for i in range(levels + 1):
            y = 0.08 + i * (h - 0.12) / levels
            box(f"board-{i + 1}", [w + 0.06, 0.04, d], [0, y, 0], wood)
        box("back", [w, h, 0.02], [0, h / 2, -d / 2 + 0.01], rnd.pick(WOODS))
        box("roof", [w + 0.3, 0.05, d + 0.2], [0, h + 0.025, 0.05], trim, turn=[rnd.between(4, 9), 0, 0])
        box("name-board", [w * 0.6, 0.16, 0.03], [0, h - 0.12, d / 2 + 0.02], trim)
        parts.append({"id": "hand-hole", "shape": "cylinder", "radius": 0.05, "height": 0.1,
                      "at": [w * 0.2, h - 0.12, d / 2 + 0.02], "turn": [90, 0, 0], "color": "#000000",
                      "cut": True})
    elif function == "table":
        w, d, h = rnd.between(1.6, 2.4), rnd.between(0.8, 1.1), rnd.between(0.72, 0.82)
        box("top", [w, 0.06, d], [0, h - 0.03, 0], wood)
        for i, (sx, sz) in enumerate(((-1, -1), (1, -1), (-1, 1), (1, 1))):
            box(f"leg-{i + 1}", [0.07, h - 0.06, 0.07], [sx * (w / 2 - 0.08), (h - 0.06) / 2, sz * (d / 2 - 0.08)], wood)
        box("tool-rail", [w - 0.2, 0.04, 0.04], [0, h * 0.35, -d / 2 + 0.08], trim)
        box("tool-board", [w * 0.7, 0.5, 0.04], [0, h + 0.25, -d / 2 + 0.02], trim)
        parts.append({"id": "vise", "shape": "cylinder", "radius": 0.06, "height": 0.12,
                      "at": [w / 2 - 0.2, h + 0.06, d / 4], "color": "#6b6f73"})
    elif function == "bench":
        w = rnd.between(1.4, 2.2)
        box("seat", [w, 0.06, 0.45], [0, 0.45, 0], wood)
        box("back", [w, 0.35, 0.05], [0, 0.66, -0.2], wood, turn=[-8, 0, 0])
        for i, x in enumerate((-w / 2 + 0.12, w / 2 - 0.12)):
            box(f"leg-{i + 1}", [0.08, 0.42, 0.4], [x, 0.21, 0], trim)
    elif function == "lamp":
        h = rnd.between(1.9, 2.5)
        parts.append({"id": "post", "shape": "cylinder", "radius": 0.06, "height": h, "at": [0, h / 2, 0], "color": "#2d3436"})
        parts.append({"id": "foot", "shape": "cylinder", "radius": 0.22, "height": 0.1, "at": [0, 0.05, 0], "color": "#2d3436"})
        box("lantern", [0.3, 0.36, 0.3], [0, h + 0.18, 0], "#f4c95d")
        parts.append({"id": "cap", "shape": "cone", "radius": 0.26, "top": 0.02, "height": 0.22,
                      "at": [0, h + 0.47, 0], "color": trim})
    elif function == "sign":
        box("post", [0.1, 1.6, 0.1], [0, 0.8, 0], wood)
        box("board", [rnd.between(0.9, 1.4), 0.5, 0.05], [0, 1.45, 0.06], trim)
    else:  # toy: a bird you can read by touch, beak first
        body = rnd.between(0.12, 0.16)
        parts.append({"id": "body", "shape": "sphere", "radius": body, "at": [0, body + 0.04, 0], "color": wood})
        parts.append({"id": "head", "shape": "sphere", "radius": body * 0.6, "at": [body * 0.9, body * 1.6, 0], "color": wood})
        parts.append({"id": "beak", "shape": "cone", "radius": 0.04, "top": 0.0, "height": 0.12,
                      "at": [body * 1.55, body * 1.6, 0], "turn": [0, 0, -90], "color": "#d49a2a"})
        for i in range(3):
            box(f"tail-ridge-{i + 1}", [0.14, 0.02, 0.1 - i * 0.02], [-body - 0.04, body + 0.06 + i * 0.03, 0], trim,
                turn=[0, 0, 20])
        box("stand", [0.22, 0.04, 0.14], [0, 0.02, 0], rnd.pick(WOODS))
    title = name or {"shelf": "Pickup shelf", "table": "Repair table", "bench": "Bench", "lamp": "Lantern post",
                     "sign": "Sign", "toy": "Wooden bird"}[function]
    return canonical({"name": title, "function": function, "parts": parts})
