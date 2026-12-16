"""Render the clickable source and schema diagram."""

from html import escape

import streamlit as st


NODES = {
    "ClinicalTrials.gov": (155, 45, 178),
    "PubMed": (655, 45, 125),
    "Europe PMC": (935, 45, 145),
    "trial": (155, 169, 130),
    "publication": (655, 169, 150),
    "study_site": (87, 292, 135),
    "source_run": (240, 292, 135),
    "registered_outcome": (424, 292, 184),
    "trial_publication": (655, 292, 180),
    "evidence": (798, 430, 137),
    "review_event": (573, 430, 150),
}
# Curves are routed separately from the data so long edges avoid the table nodes.
ROUTES = {
    ("ClinicalTrials.gov", "trial"): ("M155 68 V146", 155, 105),
    ("ClinicalTrials.gov", "study_site"): ("M104 68 C17 105 24 214 63 269", 57, 122),
    ("ClinicalTrials.gov", "registered_outcome"): ("M212 68 C289 112 406 133 424 269", 324, 132),
    ("ClinicalTrials.gov", "trial_publication"): ("M238 62 C430 89 498 170 591 269", 493, 161),
    ("PubMed", "publication"): ("M655 68 V146", 655, 105),
    ("PubMed", "trial_publication"): ("M694 68 C804 109 792 224 713 269", 787, 210),
    ("PubMed", "evidence"): ("M713 60 C881 91 903 303 815 407", 873, 172),
    ("Europe PMC", "evidence"): ("M935 68 C1015 180 1001 373 861 414", 956, 254),
    ("trial", "study_site"): ("M135 192 C130 226 98 229 87 269", 0, 0),
    ("trial", "source_run"): ("M175 192 C183 230 225 226 240 269", 0, 0),
    ("trial", "registered_outcome"): ("M214 184 C249 222 315 237 377 269", 0, 0),
    ("trial", "trial_publication"): ("M198 192 C324 239 462 208 610 269", 0, 0),
    ("publication", "trial_publication"): ("M655 192 V269", 0, 0),
    ("trial_publication", "evidence"): ("M691 315 C714 358 766 369 798 407", 0, 0),
    ("trial_publication", "review_event"): ("M629 315 C623 354 586 370 573 407", 0, 0),
    ("registered_outcome", "trial_publication"): ("M516 292 H565", 540, 327),
    ("review_event", "evidence"): ("M648 430 H729", 689, 465),
}

GRAPH = st.components.v2.component(
    "ontology_graph", html='<div class="canvas"></div>',
    css="""
        .canvas {overflow-x:auto; border:1px solid #e4dff4; border-radius:16px; background:#fcfaff;}
        svg {display:block; width:100%; min-width:760px; height:auto; font:600 15px system-ui,sans-serif;}
        .item {cursor:pointer; --fill:#f0eaff; --line:#7053b8; --ink:#32216c;}
        .source {--fill:#caf7ec; --line:#087262; --ink:#08594c;}
        .context {--line:#98601a; --ink:#75420c;}
        .hub {--fill:#6539e8; --line:#5125ca; --ink:white;}
        .paper {--fill:#f0eaff; --line:#7053b8; --ink:#32216c;}
        .passage {--fill:#e8f7ff; --line:#28769b; --ink:#184b64;}
        .cohort, .pooled {--fill:#caf7ec; --line:#087262; --ink:#08594c;}
        .review {--line:#98601a; --ink:#75420c;}
        .excluded {--line:#68657b; --ink:#56516b;}
        .box {fill:var(--fill); stroke:var(--line); stroke-width:1.5;}
        .route {fill:none; stroke:var(--line); stroke-width:1.5; pointer-events:none;}
        .context .route {stroke-dasharray:5 4;}
        .cohort .route {stroke-dasharray:5 3;}
        .hit {fill:none; stroke:transparent; stroke-width:17; pointer-events:stroke;}
        .edge-label {font-size:12px; fill:var(--ink); stroke:#fcfaff; stroke-width:6; paint-order:stroke; stroke-linejoin:round;}
        .item:hover .box, .item:focus-visible .box, .item[aria-pressed=true] .box {stroke-width:4;}
        .item:hover .route, .item:focus-visible .route, .item[aria-pressed=true] .route {stroke-width:4;}
        .item[aria-pressed=true] .edge-label, .item:focus-visible .edge-label {text-decoration:underline;}
        .item:focus-visible {outline:none;}
        text {text-anchor:middle; dominant-baseline:middle; fill:var(--ink);}
        .node-subtitle {font-size:11px; font-weight:500;}
    """,
    js="""
        export default function({parentElement, data, setTriggerValue}) {
            const canvas = parentElement.querySelector(".canvas");
            if (canvas.dataset.layout !== data.layout) {
                // Python escapes text and attributes before assembling the diagram.
                canvas.innerHTML = data.svg;
                canvas.dataset.layout = data.layout;
            }
            const updateSelection = (key) => {
                for (const item of canvas.querySelectorAll("[data-item]")) {
                    item.setAttribute("aria-pressed", String(item.dataset.item === key));
                }
            };
            updateSelection(data.selected);
            const activate = (event) => {
                if (event.type === "keydown" && !["Enter", " "].includes(event.key)) return;
                const item = event.target.closest("[data-item]");
                if (!item) return;
                event.preventDefault();
                updateSelection(item.dataset.item);
                setTriggerValue("clicked", item.dataset.item);
            };
            canvas.addEventListener("click", activate);
            canvas.addEventListener("keydown", activate);
            return () => {
                canvas.removeEventListener("click", activate);
                canvas.removeEventListener("keydown", activate);
            };
        }
    """,
)


def diagram(items, *, height=492, name="Interactive ontology graph"):
    arrows = {"fk": "#7053b8", "source": "#087262", "context": "#98601a", "passage": "#28769b",
              "pooled": "#087262", "cohort": "#087262", "review": "#98601a", "excluded": "#68657b"}
    parts = [f'<svg viewBox="0 0 1040 {height}" role="group" aria-label="{escape(name)}"><defs>']
    for kind, color in arrows.items():
        parts.append(f'<marker id="arrow-{kind}" viewBox="0 0 10 10" markerWidth="7" markerHeight="7" '
                     f'refX="9" refY="5" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10z" fill="{color}"/></marker>')
    parts.append("</defs>")
    for key, item in items.items():
        attrs = (f'role="button" tabindex="0" aria-pressed="false" data-item="{escape(key)}" '
                 f'aria-label="{escape(item["label"])}"')
        if "route" in item or "from" in item:
            curve, x, y = item["route"] if "route" in item else ROUTES[item["from"], item["table"]]
            kind = item["kind"]
            label = escape(item.get("edge_label", ""))
            edge_text = f'<text class="edge-label" x="{x}" y="{y}">{label}</text>' if label else ""
            parts.append(f'<g {attrs} class="item {kind}"><title>{escape(item["label"])}</title>'
                         f'<path class="hit" d="{curve}"/><path class="route" d="{curve}" '
                         f'marker-end="url(#arrow-{kind})"/>{edge_text}</g>')
        else:
            x, y, width = item["box"] if "box" in item else NODES[item["label"]]
            kind = "hub" if item["label"] == "trial_publication" else item["kind"]
            title = escape(item.get("title", item["label"]))
            subtitle = escape(item.get("subtitle", ""))
            text_y = y - 7 if subtitle else y
            secondary = f'<text class="node-subtitle" x="{x}" y="{y + 10}">{subtitle}</text>' if subtitle else ""
            parts.append(f'<g {attrs} class="item {kind}"><title>{escape(item["label"])}</title>'
                         f'<rect class="box" x="{x - width / 2}" y="{y - 23}" '
                         f'width="{width}" height="46" rx="13"/><text x="{x}" y="{text_y}">{title}</text>{secondary}</g>')
    return "".join([*parts, "</svg>"])
