"""A closed renderer: engine-authored data enters only escaped text nodes."""

from html import escape


POLICY = "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
COLORS = {"pine": "#185243", "berry": "#963e35"}
HEADINGS = {"open": "Still to do", "kept": "Promises kept", "lessons": "What I heard"}


def card(entry, section):
    if section == "lessons":
        text, turn = entry["lesson"], entry["heard"]
    elif section == "kept":
        if "helped" not in entry:
            return ""
        text, turn = entry["outcome"], entry["helped"]
    else:
        if "helped" in entry:
            return ""
        text, turn = entry["request"], entry["heard"]
    return (f'<article><strong>{escape(entry["name"])}</strong>'
            f'<small>Turn {int(turn)}</small><p>{escape(text)}</p></article>')


def render(site, author):
    sections = []
    for kind in site["sections"]:
        heading = HEADINGS[kind]
        cards = "".join(card(entry, kind) for entry in site["cards"])
        if cards:
            sections.append(f"<section><h2>{heading}</h2>{cards}</section>")
    return f"""<!doctype html><html lang="en"><head>
<meta http-equiv="Content-Security-Policy" content="{POLICY}">
<meta name="referrer" content="no-referrer">
<title>{escape(site["title"])}</title>
<style>
body {{ margin:0; color:#273b32; background:#f7f4e8; font:16px/1.5 Georgia,serif;
       overflow-wrap:anywhere; --accent:{COLORS[site["theme"]]} }}
header {{ padding:26px 16px; text-align:center; color:#fff7d9; background:var(--accent) }}
h1 {{ margin:0 0 6px; font-size:clamp(25px,6vw,36px) }}
section {{ margin:22px 7% }}
h2,small {{ font: bold 12px/1.5 system-ui; letter-spacing:1.4px; text-transform:uppercase }}
h2,strong {{ color:var(--accent) }}
article {{ margin:10px 0; padding:16px; background:#fffdf6; border:1px solid #ddd4bc;
           border-left:4px solid #c49448; border-radius:6px }}
strong {{ font-size:19px }}
small {{ float:right; color:#74531c; letter-spacing:.5px }}
p {{ margin:5px 0 0 }}
</style></head><body>
<header><h1>{escape(site["title"])}</h1>By {escape(author)}</header>
{"".join(sections)}</body></html>"""
