"""Standalone declarative-page sandbox. No simulator or replay dependencies."""

from html import escape


POLICY = "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
COLORS = {"pine": "#185243", "berry": "#963e35"}


def check_fields(obj, *keys):
    if not isinstance(obj, dict) or obj.keys() != set(keys):
        raise ValueError("invalid page fields")


def text(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 500:
        raise ValueError("expected text of 1–500 characters")
    return escape(value)


def bounded_list(value, limit):
    if not isinstance(value, list) or not 1 <= len(value) <= limit:
        raise ValueError(f"expected list of 1–{limit} entries")
    return value


def render(site):
    check_fields(site, "title", "author", "theme", "sections")
    if not isinstance(site["theme"], str) or site["theme"] not in COLORS:
        raise ValueError("unknown theme")
    sections = []
    for section in bounded_list(site["sections"], 4):
        check_fields(section, "heading", "items")
        cards = []
        for item in bounded_list(section["items"], 64):
            check_fields(item, "name", "source", "text")
            source = item["source"]
            if type(source) is not int or not 1 <= source < 2**63:
                raise ValueError("expected positive source turn")
            cards.append(f'<article><strong>{text(item["name"])}</strong>'
                         f'<small>Turn {source}</small><p>{text(item["text"])}</p></article>')
        sections.append(f'<section><h2>{text(section["heading"])}</h2>{"".join(cards)}</section>')
    return f"""<!doctype html><html lang="en"><head>
<meta http-equiv="Content-Security-Policy" content="{POLICY}">
<meta name="referrer" content="no-referrer">
<title>{text(site["title"])}</title>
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
<header><h1>{text(site["title"])}</h1>By {text(site["author"])}</header>
{"".join(sections)}</body></html>"""


def standalone(page):
    """A complete local HTML file with a separate, permissionless child document."""
    srcdoc = escape(render(page))
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Local site preview</title>'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<meta http-equiv="Content-Security-Policy" content="{POLICY}; frame-src \'self\'">'
            '<style>body{margin:0}iframe{display:block;width:100%;height:100vh;border:0}</style>'
            f'</head><body><iframe title="Local preview" sandbox="" referrerpolicy="no-referrer" '
            f'srcdoc="{srcdoc}"></iframe></body></html>')


if __name__ == "__main__":
    import json
    import sys
    print(standalone(json.load(sys.stdin)))
