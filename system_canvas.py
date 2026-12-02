"""Locally hosted, theme-aware v2 diagram component with automatic layout."""

from html import escape
from pathlib import Path

import streamlit as st

from system_reliability import gate, walk


def svg(tree, mode="RBD", selected=None, values=None):
    values = values or {}
    symbols = {n["id"]: i + 1 for i, n in enumerate(walk(tree))}
    fault = mode == "Fault tree"
    gap = 34

    def size(n):
        if n["kind"] == "part":
            return 168, 76
        sizes = [size(c) for c in n["children"]]
        if not sizes:
            return 250, 130
        if fault:
            return max(190, sum(w for w, h in sizes) + gap * (len(sizes) - 1)), 120 + max(
                h for w, h in sizes
            )
        if n["kind"] == "series":
            return 60 + sum(w for w, h in sizes) + gap * (len(sizes) - 1), 84 + max(
                h for w, h in sizes
            )
        return 90 + max(w for w, h in sizes), 64 + sum(h for w, h in sizes) + 24 * (len(sizes) - 1)

    width, height = size(tree)
    pieces = []

    def line(x1, y1, x2, y2):
        pieces.append(
            f'<path d="M{x1},{y1} L{x2},{y2}" fill="none" stroke="var(--st-text-color,#17332e)" stroke-width="1.7" opacity=".55"/>'
        )

    def box(n, x, y, w, h, group=False):
        color = "#087f72" if n["id"] == selected else "#9eb7ae"
        pieces.append(
            f'<g role="button" tabindex="0" aria-label="{escape(n["name"], quote=True)}" data-node="{escape(n["id"], quote=True)}" class="node">'
        )
        pieces.append(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="var(--st-secondary-background-color,#edf3f0)" stroke="{color}" stroke-width="{3 if n["id"] == selected else 1.3}"/>'
        )
        title = escape(n["name"][:25])
        caption = gate(n, fault)
        if n["kind"] == "part":
            caption = (
                ("F" if fault else "R")
                + str(symbols[n["id"]])
                + " · "
                + n.get("source", {}).get("model", "No model")
                if n.get("source")
                else "Deployment item"
                if n.get("deployment")
                else "No model selected"
            )
        pieces.append(
            f'<text x="{x + w / 2}" y="{y + 25}" text-anchor="middle" class="title">{title}</text><text x="{x + w / 2}" y="{y + 46}" text-anchor="middle" class="caption">{escape(caption)}</text>'
        )
        if n["id"] in values:
            pieces.append(
                f'<text x="{x + w / 2}" y="{y + 64}" text-anchor="middle" class="value">{(1 - values[n["id"]] if fault else values[n["id"]]):.3%}</text>'
            )
        pieces.append("</g>")

    def draw(n, x, y):
        w, h = size(n)
        children = n.get("children", [])
        if n["kind"] == "part":
            box(n, x, y, w, h)
            return
        if fault:
            box(n, x + w / 2 - 90, y, 180, 76)
            offset = x
            for c in children:
                cw, ch = size(c)
                line(x + w / 2, y + 76, x + w / 2, y + 96)
                line(x + w / 2, y + 96, offset + cw / 2, y + 96)
                line(offset + cw / 2, y + 96, offset + cw / 2, y + 120)
                draw(c, offset, y + 120)
                offset += cw + gap
        else:
            pieces.append(
                f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" fill="none" stroke="#bacdc5" stroke-dasharray="5,4"/>'
            )
            pieces.append(
                f'<g role="button" tabindex="0" aria-label="{escape(n["name"], quote=True)}" data-node="{escape(n["id"], quote=True)}" class="node"><rect x="{x + 8}" y="{y + 6}" width="{min(w - 16, 300)}" height="32" rx="6" fill="{"#d0ebe3" if n["id"] == selected else "var(--st-secondary-background-color,#edf3f0)"}"/><text x="{x + 18}" y="{y + 28}" class="title">{escape(n["name"][:24])} · {escape(gate(n))}</text></g>'
            )
            if not children:
                pieces.append(
                    f'<text x="{x + 20}" y="{y + 80}" class="caption">Add a part or group</text>'
                )
                return
            if n["kind"] == "series":
                mid = y + h / 2
                offset = x + 30
                line(x, mid, offset, mid)
                for c in children:
                    cw, ch = size(c)
                    draw(c, offset, mid - ch / 2)
                    line(offset + cw, mid, min(offset + cw + gap, x + w), mid)
                    offset += cw + gap
            else:
                offset = y + 48
                entry = x + 22
                end = x + w - 22
                for c in children:
                    cw, ch = size(c)
                    mid = offset + ch / 2
                    line(entry, y + h / 2, entry, mid)
                    line(entry, mid, x + (w - cw) / 2, mid)
                    draw(c, x + (w - cw) / 2, offset)
                    line(x + (w + cw) / 2, mid, end, mid)
                    line(end, mid, end, y + h / 2)
                    offset += ch + 24
                line(x, y + h / 2, entry, y + h / 2)
                line(end, y + h / 2, x + w, y + h / 2)

    draw(tree, 25, 25)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width + 50} {height + 50}" width="100%" height="420" aria-label="{mode}"><style>.title{{font:600 13px sans-serif;fill:var(--st-text-color,#17332e)}}.caption{{font:11px sans-serif;fill:var(--st-text-color,#647a70)}}.value{{font:12px sans-serif;fill:#087f72}}.node{{cursor:pointer}}.node:focus{{outline:none}}.node:focus rect{{stroke:#c8803d;stroke-width:3}}</style>'
        + "".join(pieces)
        + "</svg>"
    )


def render(tree, mode, key, selected=None, values=None, on_select=None):
    canvas = st.components.v2.component(
        "reliability_system_canvas",
        html='<div class="tools"><button class="zoom-in" aria-label="Zoom in diagram">+</button><button class="zoom-out" aria-label="Zoom out diagram">−</button><button class="fit">Fit diagram</button><span>Click a block to inspect · drag background to pan</span></div><div class="drawing"></div>',
        css=".tools{display:flex;gap:8px;align-items:center;font-family:var(--st-font);font-size:12px;color:var(--st-text-color)}button{border:1px solid #aec6bd;border-radius:7px;background:var(--st-secondary-background-color);color:var(--st-text-color);padding:6px 12px;cursor:pointer}.drawing{border:1px solid #d5e3dc;border-radius:12px;margin-top:10px;overflow:hidden;touch-action:none}",
        js=Path(__file__).with_name("components").joinpath("system_canvas", "index.js").read_text(),
    )

    def selected_changed():
        value = st.session_state[key].select
        if on_select and value:
            on_select(value)

    return canvas(
        data={"svg": svg(tree, mode, selected, values)}, key=key, on_select_change=selected_changed
    )


def printable_diagram(tree, mode):
    """Render our small SVG vocabulary as a vector PDF drawing (no browser)."""
    from defusedxml import ElementTree
    from reportlab.graphics.shapes import Drawing, Line, Rect, String
    from reportlab.lib.colors import HexColor

    root = ElementTree.fromstring(svg(tree, mode))
    _, _, w, h = map(float, root.attrib["viewBox"].split())
    drawing = Drawing(w, h)
    for item in root.iter():
        tag = item.tag.split("}")[-1]
        a = item.attrib
        if tag == "rect":
            fill = a.get("fill", "none")
            color = (
                None if fill == "none" else HexColor(fill if fill.startswith("#") else "#edf3f0")
            )
            shape = Rect(
                float(a["x"]),
                h - float(a["y"]) - float(a["height"]),
                float(a["width"]),
                float(a["height"]),
                rx=float(a.get("rx", 0)),
                fillColor=color,
                strokeColor=HexColor(a.get("stroke", "#9eb7ae")),
                strokeWidth=float(a.get("stroke-width", 1)),
            )
            if "stroke-dasharray" in a:
                shape.strokeDashArray = [5, 4]
            drawing.add(shape)
        elif tag == "path":
            start, end = a["d"].split(" L")
            x1, y1 = map(float, start[1:].split(","))
            x2, y2 = map(float, end.split(","))
            drawing.add(
                Line(x1, h - y1, x2, h - y2, strokeColor=HexColor("#6b8279"), strokeWidth=1.7)
            )
        elif tag == "text":
            drawing.add(
                String(
                    float(a["x"]),
                    h - float(a["y"]),
                    item.text or "",
                    fontName="Helvetica-Bold" if a.get("class") == "title" else "Helvetica",
                    fontSize=13 if a.get("class") == "title" else 11,
                    textAnchor=a.get("text-anchor", "start"),
                    fillColor=HexColor("#17332e"),
                )
            )
    factor = min(6.8 * 72 / w, 3.4 * 72 / h, 1.0)
    drawing.scale(factor, factor)
    drawing.width = w * factor
    drawing.height = h * factor
    return drawing
