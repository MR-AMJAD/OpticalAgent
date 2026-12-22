"""Self-contained HTML reports (no external resources, every value escaped)."""
from __future__ import annotations

import html
import json


class Svg(str):
    """Markup from ``figure.to_svg``; the only section content that is not escaped."""


CSS = ("body{font-family:system-ui,Segoe UI,Arial,sans-serif;max-width:960px;margin:2em auto;color:#1d2433}"
       "h1{font-size:1.5em}h2{font-size:1.15em;border-bottom:1px solid #d5dae3;padding-bottom:.2em}"
       "table{border-collapse:collapse;margin:.5em 0}td,th{border:1px solid #d5dae3;padding:.25em .6em;"
       "text-align:left;font-variant-numeric:tabular-nums}th{background:#f2f4f8}.note{color:#5a6475}"
       "pre{background:#f6f8fa;padding:.6em;overflow:auto}")


def fmt(v, sig: int = 6) -> str:
    if isinstance(v, float):
        return f"{v:.{sig}g}"
    return str(v)


def _flat(d: dict, prefix: str = "") -> list[tuple[str, object]]:
    rows = []
    for k, v in d.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict):
            rows += _flat(v, key + ".")
        elif isinstance(v, (list, tuple)) and v and isinstance(v[0], dict):
            rows.append((key, f"[{len(v)} rows]"))
        else:
            rows.append((key, v))
    return rows


def table(rows: list[tuple[str, object]]) -> str:
    body = "".join(f"<tr><th>{html.escape(str(k))}</th><td>{html.escape(fmt(v))}</td></tr>" for k, v in rows)
    return f"<table>{body}</table>"


def render(title: str, sections: list[tuple[str, object]], assumptions: list[str] = (), validity: list[str] = (),
           reproducibility: dict | None = None) -> str:
    parts = [f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>{html.escape(title)}</title>"
             f"<style>{CSS}</style></head><body><h1>{html.escape(title)}</h1>"
             "<p class='note'>Simulation results from synthetic reference parameters unless a value is labelled "
             "measured or commercial verification.</p>"]
    if assumptions:
        parts.append("<h2>Assumptions</h2><ul>" + "".join(f"<li>{html.escape(a)}</li>" for a in assumptions) + "</ul>")
    for head, content in sections:
        parts.append(f"<h2>{html.escape(head)}</h2>")
        if isinstance(content, dict):
            parts.append(table(_flat(content)))
        elif isinstance(content, Svg):
            parts.append(content)
        else:
            parts.append(f"<pre>{html.escape(str(content))}</pre>")
    if validity:
        parts.append("<h2>Model validity</h2><ul>" + "".join(f"<li>{html.escape(v)}</li>" for v in validity) + "</ul>")
    rep = dict(reproducibility or {})
    parts.append("<h2>Reproducibility</h2><pre>" + html.escape(json.dumps(rep, indent=2, sort_keys=True)) + "</pre>")
    parts.append("</body></html>\n")
    return "".join(parts)
