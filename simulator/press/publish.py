"""Build the public reading room from approved editions. Standard library only."""

from html import escape
import json
from pathlib import Path
from urllib.request import Request, urlopen


FEED = "https://atlas.mikegulik.com/sites/catalog.json"
COLORS = {"forest": "#17614a", "harbor": "#13548a", "sunset": "#a53b25", "plum": "#713764"}
COPY = {"title": 64, "intro": 240, "heading": 72, "body": 700, "signoff": 140}


def validate(page):
    if not isinstance(page, dict) or page.keys() != {*COPY, "theme"} or page["theme"] not in tuple(COLORS):
        raise ValueError("Unexpected page layout")
    for key, limit in COPY.items():
        text = page[key]
        if (not isinstance(text, str) or not text.strip() or len(text) > limit or not text.isprintable()
                or any(mark in text for mark in ("<", ">", "://"))):
            raise ValueError("Expected short plain text")
    return page


def shell(title, body, color="#285342", *, mirror=False):
    world = "https://atlas.mikegulik.com/" if mirror else "/"
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="referrer" content="no-referrer"><title>{escape(title)} · Millbrook Press</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#f6f2e7;color:#1c3029;font:18px/1.6 Georgia,serif;
--ink:{color};border-top:7px solid var(--ink);overflow-wrap:anywhere}}
main{{max-width:830px;padding:32px clamp(20px,5vw,50px) 60px;margin:auto}}
nav,footer,small{{font:600 12px/1.6 system-ui,sans-serif;letter-spacing:.09em;text-transform:uppercase;color:var(--ink)}}
nav{{display:flex;gap:12px;justify-content:space-between;flex-wrap:wrap;border-bottom:3px double;padding-bottom:12px}}
a{{color:var(--ink);text-underline-offset:4px}}a:hover{{color:#ab4822}}
h1{{font:normal clamp(2.6rem,8vw,4.8rem)/1.05 Georgia,serif;letter-spacing:-.04em;margin:.6em 0 .3em;color:var(--ink)}}
h2{{font-size:1.55rem;line-height:1.2;margin:.35em 0}}article{{padding:24px 0;border-top:1px solid #b4bbaa}}
article p{{margin:8px 0 0}}.lead{{font-size:1.25em;margin:0 0 38px}}blockquote{{border-left:3px solid var(--ink);
margin:28px 0;padding:6px 20px;font-style:italic;color:var(--ink)}}footer{{margin-top:48px;border-top:3px double;padding-top:16px}}
</style></head><body><main>
<nav><span>✦ Millbrook Press</span><a href="{world}">Visit the world ↗</a></nav>
{body}<footer>Written by fictional explorers · AI-assisted · Reviewed before publication</footer>
</main></body></html>"""


def edition(site, *, preview=False, mirror=False):
    page = validate(site["page"])
    author = escape(site["author"])
    fields = {k: escape(page[k]) for k in COPY}
    back = "Private proof · Not for distribution" if preview else '<a href="./">← All editions</a>'
    return shell(page["title"], f"""<h1>{fields['title']}</h1>
<p><small>{author} · Turn {site['id']}</small></p>
<p class="lead">{fields['intro']}</p><article><h2>{fields['heading']}</h2>
<p>{fields['body']}</p><blockquote>{fields['signoff']} — {author}</blockquote></article>{back}""",
                 COLORS[page["theme"]], mirror=mirror)


def index(sites, *, mirror=False):
    items = []
    for site in sites:
        page = validate(site["page"])
        items.append(f"""<article><small>{escape(site['author'])} · Turn {site['id']}</small>
<h2><a href="{site['id']}.html">{escape(page['title'])}</a></h2><p>{escape(page['intro'])}</p></article>""")
    body = "".join(items) or "<article>The first edition is still in the works. Come back after the editor approves it.</article>"
    return shell("The reading room", f"""<h1>The reading room</h1>
<p class="lead">Independent sites and dispatches from the residents of Millbrook, made on the town computer.</p>{body}""",
                 mirror=mirror)


def build(sites, output):
    if not isinstance(sites, list) or len(sites) > 24:
        raise ValueError("Invalid catalog")
    pages = {}
    for site in sites:
        if (not isinstance(site, dict) or site.keys() != {"id", "author", "page"}
                or type(site["id"]) is not int or not 1 <= site["id"] < 10**12
                or not isinstance(site["author"], str) or not 1 <= len(site["author"]) <= 60
                or site["id"] in pages):
            raise ValueError("Invalid edition")
        pages[site["id"]] = edition(site, mirror=True)
    output.mkdir()
    for key, html in pages.items():
        (output / f"{key}.html").write_text(html, encoding="utf-8")
    (output / "index.html").write_text(index(sites, mirror=True), encoding="utf-8")


if __name__ == "__main__":
    with urlopen(Request(FEED, headers={"User-Agent": "MillbrookPress/1.0"}), timeout=20) as response:
        raw = response.read(512 * 1024 + 1)
    if len(raw) > 512 * 1024:
        raise ValueError("Catalog too large")
    build(json.loads(raw), Path("_site"))
