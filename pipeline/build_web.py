"""
Turn pipeline output + the app template into shippable web files.

  web/app.html        -> source template (fetches data/*.json at runtime)
  web/index.html      -> same file, for GitHub Pages (data/ served alongside)
  web/standalone.html -> self-contained: all JSON embedded, double-clickable

Run after pipeline/build.py:  python pipeline/build_web.py
"""
import json, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "web")
DATA = os.path.join(WEB, "data")

FILES = ["summary.json", "neighbourhoods.geojson", "subregions.geojson", "facilities.json"]


LEAFLET_LINK = '<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.css">'


def inline_leaflet_css(html):
    """Replace the external Leaflet stylesheet with an inline copy so the page is
    self-sufficient (artifact CSP blocks non-Google external stylesheets)."""
    css_path = os.path.join(WEB, "vendor", "leaflet.min.css")
    if not os.path.exists(css_path):
        return html
    css = open(css_path, encoding="utf-8").read()
    return html.replace(LEAFLET_LINK, "<style>/* leaflet 1.9.4 */\n" + css + "</style>", 1)


def main():
    app = open(os.path.join(WEB, "app.html"), encoding="utf-8").read()
    app = inline_leaflet_css(app)

    # index.html (fetches ./data/*.json) — for Pages deployment
    with open(os.path.join(WEB, "index.html"), "w", encoding="utf-8") as fh:
        fh.write(app)

    # standalone: inject window.__DATA__ before the app script
    embedded = {f: json.load(open(os.path.join(DATA, f))) for f in FILES}
    blob = "<script>window.__DATA__=" + json.dumps(embedded, separators=(",", ":")) + ";</script>\n"
    marker = '<script src="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.js"></script>'
    standalone = app.replace(marker, blob + marker, 1)
    out = os.path.join(WEB, "standalone.html")
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(standalone)
    print(f"Wrote index.html and standalone.html ({os.path.getsize(out)//1024} KB).")


if __name__ == "__main__":
    main()
