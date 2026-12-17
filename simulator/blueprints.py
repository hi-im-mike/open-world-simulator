"""Atlas projects: assemble the same coloured solids for the viewer and Sculta."""

import math

from . import designs


WOOD = "#85462e"
TIMBER = "#502e32"
BRASS = "#ffbc45"
LINEN = "#fff1ce"
TEAL = "#158c90"
CORAL = "#e94e46"


def _box(name, size, at, color, turn=None):
    return {"id": name, "shape": "box", "size": size, "at": at, "color": color,
            "turn": turn or [0, 0, 0]}


def _cylinder(name, radius, height, at, color, turn=None):
    return {"id": name, "shape": "cylinder", "radius": radius, "height": height,
            "at": at, "color": color, "turn": turn or [0, 0, 0]}


def _cone(name, bottom, top, height, at, color):
    return {"id": name, "shape": "cone", "radius": bottom, "top": top,
            "height": height, "at": at, "color": color}


def _sphere(name, radius, at, color):
    return {"id": name, "shape": "sphere", "radius": radius, "at": at, "color": color}


def _details(modules, accents, *, banner, lantern, cargo, finial):
    """Mount shared fittings at each landmark's sockets. The canopy is bespoke."""
    parts = []
    if "banner" in modules:
        x, y, z, direction = banner
        parts.extend([
            _cylinder("banner-staff", .027, .56, [x, y + .28, z], TIMBER),
            _box("banner", [.57, .23, .045], [x + direction * .28, y + .42, z], accents[0]),
        ])
    if "lantern" in modules:
        x, y, z = lantern
        parts.extend([
            _cylinder("lantern-base", .13, .06, [x, y, z], TIMBER),
            _cylinder("lantern", .11, .21, [x, y + .13, z], "#ffdf63"),
            _cone("lantern-hood", .16, .055, .11, [x, y + .28, z], accents[1]),
        ])
    if "cargo" in modules:
        x, y, z = cargo
        parts.extend([
            _cylinder("cargo", .205, .45, [x, y + .225, z], WOOD),
            _cylinder("cargo-hoop", .218, .12, [x, y + .23, z], accents[2]),
        ])
    if "finial" in modules:
        x, y, z = finial
        parts.extend([
            _cone("finial-socket", .125, .045, .14, [x, y + .055, z], accents[3]),
            _sphere("finial", .105, [x, y + .17, z], BRASS),
        ])
    return parts


def _ferry(paint, accents, modules):
    parts = [
        _box("keel", [2.24, .22, .92], [0, .11, 0], "#21394e"),
        _box("hull", [2.36, .31, 1.12], [0, .305, 0], paint),
        _box("bow", [.27, .63, 1.085], [1.26, .33, 0], accents[1], [0, 0, -40]),
        _box("stern", [.27, .63, 1.085], [-1.26, .33, 0], accents[1], [0, 0, 40]),
        _box("deck", [2.82, .09, 1.16], [0, .495, 0], accents[2]),
        _cylinder("mast", .055, 2.38, [0, 1.71, 0], TIMBER),
        _box("boom", [1.46, .075, .09], [-.68, 1.285, 0], WOOD),
        _box("forestay", [.035, 2.58, .035], [.71, 1.63, 0], TIMBER, [0, 0, 33.4]),
    ]
    # Broad, stepped cloth panels bulge at the belly. Leave a wedge of sky
    # between the mast and the smaller sail suspended from the diagonal stay.
    for i, (width, color) in enumerate(((1.35, LINEN), (1.23, paint), (1.02, LINEN),
                                        (.74, accents[0]), (.4, LINEN))):
        parts.append(_box(f"mainsail-{i}", [width, .29, .16 - .035 * abs(i - 2)],
                          [-width / 2, 1.465 + i * .29, 0], color))
    for i, (width, color) in enumerate(((.65, accents[3]), (.5, LINEN), (.36, accents[4]), (.22, LINEN))):
        right = .94 - i * .21
        parts.append(_box(f"jib-{i}", [width, .32, .075], [right - width / 2, 1.29 + i * .32, 0], color))
    if "canopy" in modules:
        parts.extend([
            _cylinder("canopy-post", .035, .52, [-.94, .79, .19], WOOD),
            _cone("canopy", .43, .07, .19, [-.94, 1.12, .19], paint),
        ])
    return parts + _details(modules, accents, banner=(0, 2.43, 0, 1), lantern=(1.18, .56, .37),
                            cargo=(.57, .54, .26), finial=(0, 2.83, 0))


def _mill(paint, accents, modules):
    parts = [
        _cone("foundation", .86, .81, .2, [0, .1, 0], "#746275"),
        _cone("tower", .8, .51, 2.02, [0, 1.2, 0], LINEN),
        _cylinder("gallery", .69, .095, [0, 1.32, 0], accents[2]),
        _cylinder("eaves", .74, .12, [0, 2.19, 0], TIMBER),
        _cone("roof", .76, .085, .64, [0, 2.56, 0], paint),
        _box("door", [.4, .67, .18], [0, .49, .72], WOOD),
        _cylinder("arch", .2, .18, [0, .82, .72], WOOD, [90, 0, 0]),
        _sphere("knob", .045, [.12, .51, .815], BRASS),
        _cylinder("window", .145, 1.23, [0, 1.78, 0], "#21445b", [90, 0, 0]),
        _cylinder("axle", .105, .4, [0, 1.81, .72], TIMBER, [90, 0, 0]),
        _sphere("hub", .17, [0, 1.81, .94], BRASS),
    ]
    # Each pair of opposite blades shares one spar. Bias all four cloth
    # panels to the same side of their radial line for a pinwheel silhouette.
    for i, color in enumerate((accents[0], accents[1], accents[3], accents[4])):
        angle = 34 + i * 90
        turn = [0, 0, angle - 360 if angle > 180 else angle]
        if i < 2:
            parts.append(_box(f"spar-{i}", [2.76, .075, .085], [0, 1.81, .845], TIMBER, turn))
        c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        at = [.92 * c - .143 * s, 1.81 + .92 * s + .143 * c, .85]
        parts.append(_box(f"blade-{i}", [.9, .26, .06], at, color, turn))
    if "canopy" in modules:
        parts.extend([
            _box("canopy", [.68, .065, .51], [0, 1.14, .86], paint, [14, 0, 0]),
            _box("canopy-trim", [.71, .09, .065], [0, 1.06, 1.09], BRASS),
        ])
    return parts + _details(modules, accents, banner=(-.55, 2.2, 0, -1), lantern=(.45, .21, .7),
                            cargo=(-.83, 0, .56), finial=(0, 2.83, 0))


def _exchange(paint, accents, modules):
    parts = [
        _box("booth", [2.16, .78, 1.02], [0, .39, 0], WOOD),
        _box("panel", [1.95, .51, .045], [0, .39, .52], paint),
        _box("counter", [2.38, .13, 1.26], [0, .835, 0], BRASS),
        _box("left-post", [.125, 1.58, .125], [-1.04, 1.61, -.37], TIMBER),
        _box("right-post", [.125, 1.58, .125], [1.04, 1.61, -.37], TIMBER),
        _box("fascia", [2.49, .2, .08], [0, 1.98, .825], LINEN),
        _cone("basket", .26, .37, .25, [-.49, 1.02, .16], accents[2]),
        _sphere("melon", .265, [-.49, 1.165, .16], accents[3]),
        _cone("jar", .245, .125, .52, [.47, 1.155, .21], accents[4]),
    ]
    # Alternate long fringed stripes and plain linen on a pitched sunshade.
    for i, color in enumerate((accents[0], LINEN, paint, LINEN, accents[1])):
        x = (i - 2) * .5
        parts.append(_box(f"stripe-{i}", [.5, .105, 1.86], [x, 2.29, 0], color, [16, 0, 0]))
        if i % 2 == 0:
            parts.append(_box(f"fringe-{i}", [.5, .285, .08], [x, 1.925, .885], color))
    if "canopy" in modules:
        parts.extend([
            _box("canopy", [.58, .09, 1.48], [-1.35, 1.85, 0], accents[1], [0, 0, 23]),
            _box("canopy-brace", [.54, .07, .07], [-1.25, 1.66, -.37], TIMBER, [0, 0, -36]),
        ])
    return parts + _details(modules, accents, banner=(.94, 2.42, -.66, 1), lantern=(-.5, 1.59, .79),
                            cargo=(1.25, 0, .38), finial=(-.96, 2.54, -.78))


def _civic(kind, paint, accent):
    if kind == "lighthouse":
        return [_cone("tower", .73, .43, 2.1, [0, 1.05, 0], LINEN),
                _cylinder("stripe", .64, .33, [0, .99, 0], paint),
                _cylinder("gallery", .65, .14, [0, 2.08, 0], TIMBER),
                _cylinder("lens", .39, .53, [0, 2.4, 0], BRASS),
                _cone("cap", .57, .04, .37, [0, 2.82, 0], paint)]
    if kind in ("road", "bridge"):
        parts = [_box("deck", [3, .16, 1.12], [0, .12, 0], accent)]
        for i in range(7):
            parts.append(_box(f"plank-{i}", [.36, .1, 1.15], [i * .42 - 1.26, .2, 0], WOOD))
        if kind == "bridge":
            for i, z in enumerate((-.51, .51)):
                for j, x in enumerate((-1.25, 1.25)):
                    parts.append(_box(f"post-{i}-{j}", [.12, .76, .12], [x, .38, z], TIMBER))
                parts.append(_box(f"rail-{i}", [2.8, .12, .1], [0, .72, z], paint))
        return parts
    height = {"shelter": .95, "waystation": 1.35, "inn": 2.05, "festival-hall": 1.7}[kind]
    parts = [_box("walls", [2.3, height, 1.48], [0, height / 2, 0], LINEN),
             _box("door", [.49, .79, .12], [0, .39, .75], TIMBER)]
    for i, x in enumerate((-.67, .67)):
        parts.append(_box(f"roof-{i}", [1.55, .18, 1.8], [x, height + .21, 0], paint,
                          [0, 0, 23 if not i else -23]))
        parts.append(_box(f"window-{i}", [.39, .39, .12], [x, height - .39, .74], BRASS))
    if kind != "shelter":
        parts.append(_box("awning", [1.36, .13, .55], [0, .91, .92], accent))
    if kind == "festival-hall":
        parts.append(_sphere("crest", .22, [0, 1.38, .78], CORAL))
    return parts


def design(project):
    """Give contributors paint slots in arrival order, even on the bare hull or building."""
    kind = project["kind"]
    build = {"ferry": _ferry, "mill": _mill, "exchange": _exchange}.get(kind)
    accents = [CORAL, TEAL, BRASS, TEAL, CORAL]
    for i, contribution in enumerate(project["contributions"][:len(accents)]):
        accents[i] = contribution["color"]
    parts = (build(project["color"], accents, project["modules"][:3]) if build
             else _civic(kind, project["color"], accents[0]))
    return designs.canonical({"name": project["title"], "function": kind, "parts": parts},
                             limits=(3.2, 3.2, 2.2))
