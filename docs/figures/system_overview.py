"""Draw the overview figure of the implemented system as SVG, at the width of a two-column page."""

from pathlib import Path

W, H = 1200, 812
OUT = Path(__file__).with_suffix(".svg")
TEAL, BLUE, AMBER, RED, INK = "#2F7D6B", "#2F5D9B", "#A8691A", "#B23A3A", "#2B2B2B"
FILL = {TEAL: "#EDF6F3", BLUE: "#EEF3FA", AMBER: "#FBF4E8", INK: "#F4F4F4"}
parts: list[str] = []


def text(x, y, words, size=14, weight=400, color=INK, anchor="middle", turn=None, style="normal"):
    spin = f' transform="rotate({turn} {x} {y})"' if turn else ""
    parts.append(
        f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{color}" '
        f'font-style="{style}" text-anchor="{anchor}" '
        f'dominant-baseline="central"{spin}>{words}</text>'
    )


def lane(y, h, color, title):
    parts.append(
        f'<rect x="20" y="{y}" width="1142" height="{h}" rx="10" fill="{FILL[color]}" '
        f'stroke="{color}" stroke-opacity=".45"/>'
    )
    text(36, y + 19, title, 16, 700, color, "start")


def box(x, y, w, h, title, lines=(), color=INK, dashed=False):
    dash = ' stroke-dasharray="5 4"' if dashed else ""
    parts.append(
        f'<rect class="box" x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="#FFF" '
        f'stroke="{color}" stroke-width="1.3"{dash}/>'
    )
    middle = y + h / 2 - 8.5 * len(lines)
    text(x + w / 2, middle, title, 15, 700)
    for number, line in enumerate(lines, 1):
        text(x + w / 2, middle + 1 + 17 * number, line, 13.5, 400, "#444")


def arrow(points, color=INK, dashed=False, head=True):
    path = "M" + " L".join(f"{x} {y}" for x, y in points)
    dash = ' stroke-dasharray="6 4"' if dashed else ""
    end = f' marker-end="url(#h{color[1:]})"' if head else ""
    parts.append(
        f'<path d="{path}" fill="none" stroke="{color}" stroke-width="1.6" '
        f'stroke-linejoin="round"{dash}{end}/>'
    )


lane(14, 158, TEAL, "Learning across sessions")
top = (
    ("Project knowledge", ("wiki pages, findings", "with their evidence")),
    ("Lessons", ("general causes, kept", "once a person accepts")),
    ("Inquiry record", ("which checks decided,", "which told nothing")),
    ("Turn notes", ("conclusion, reasons,", "what was ruled out")),
    ("Past turns", ("full text, searched", "when it is needed")),
)
for number, (title, lines) in enumerate(top):
    box(46 + 222 * number, 72, 196, 82, title, lines, TEAL)
arrow([(490, 113), (467, 113)], TEAL)
arrow([(934, 113), (911, 113)], TEAL)
arrow([(1032, 72), (1032, 55), (366, 55), (366, 69)], TEAL)

lane(232, 268, BLUE, "Agent work")
Y, T = 318, 84
box(32, Y, 74, T, "Request", (), INK)
box(128, Y, 114, T, "Context", ("only what this", "turn needs"), BLUE)
box(264, Y, 116, T, "Plan", ("one agent, or", "a task graph"), BLUE)
parts.append(
    f'<rect x="402" y="268" width="488" height="184" rx="8" fill="#DFE9F6" stroke="{BLUE}" '
    'stroke-opacity=".6"/>'
)
text(646, 288, "Predict, act, compare (when the cause is unclear)", 15, 700, BLUE)
loop = (
    ("Causes", ("at least two", "that could fit")),
    ("Predict", ("what each", "would show")),
    ("Act", ("tool call, after", "permission")),
    ("Compare", ("result against", "prediction")),
)
for number, (title, lines) in enumerate(loop):
    box(411 + 122 * number, Y, 104, T, title, lines, BLUE)
    if number:
        arrow([(393 + 122 * number, 360), (408 + 122 * number, 360)])
arrow([(829, 402), (829, 424), (463, 424), (463, 405)], RED)
text(646, 439, "no match: rule the cause out, or look for a new one", 13.5, 400, RED)
box(912, Y, 112, T, "Check", ("before anyone", "uses the result"), BLUE, True)
box(1048, Y, 102, T, "Answer", ("and changed", "files"), INK)
for start, end in ((106, 125), (242, 261), (380, 399), (890, 909), (1024, 1045)):
    arrow([(start, 360), (end, 360)])

arrow([(185, 172), (185, 315)], TEAL)
text(196, 202, "recalled and rechecked", 13.5, 400, TEAL, "start")
arrow([(588, 268), (588, 157)], TEAL)
text(599, 202, "outcome of each prediction", 13.5, 400, TEAL, "start")
arrow([(1099, 318), (1099, 157)], TEAL)
text(1088, 202, "turn saved", 13.5, 400, TEAL, "end")

arrow([(968, 402), (968, 476), (322, 476), (322, 405)], RED)
text(646, 487, "rejected: try again, or redo from the task where the error began", 13.5, 400, RED)

lane(560, 236, AMBER, "Observability")
V, U = 614, 100
box(32, V, 116, U, "Other agents", ("LangGraph,", "OpenAI, Claude", "via adapters"), INK)
box(
    172,
    V,
    150,
    U,
    "Evidence ledger",
    ("model calls, tools,", "files, decisions;", "hash-chained"),
    AMBER,
)
box(346, V, 134, U, "Verify", ("is the record", "complete and", "unchanged?"), AMBER)
box(504, V, 148, U, "Trace back", ("rank the likely", "origin of the", "failure"), AMBER)
box(676, V, 148, U, "Trace forward", ("every run the", "bad result", "reached"), AMBER)
box(893, V, 150, U, "Contain", ("withdraw, stop", "affected tasks,", "restore files"), AMBER)
box(1064, V, 90, U, "Status", ("accepted,", "unknown or", "withdrawn"), AMBER)
box(172, 742, 308, 40, "Signed copies outside the project", (), AMBER, True)
for start, end in ((148, 169), (322, 343), (480, 501), (652, 673), (824, 890), (1043, 1061)):
    arrow([(start, 664), (end, 664)])
arrow([(247, 714), (247, 739)], AMBER, True)
arrow([(413, 742), (413, 717)], AMBER, True)
arrow([(247, 500), (247, 611)], AMBER)
text(258, 530, "every step and every handover", 13.5, 400, AMBER, "start")
arrow([(968, 614), (968, 476)], RED, False, False)
text(957, 530, "stop and redo what was affected", 13.5, 400, RED, "end")
arrow([(1154, 664), (1176, 664), (1176, 113), (1165, 113)], RED)
text(1189, 388, "withdrawn results are hidden or marked in memory", 13.5, 400, RED, turn=90)

arrow([(640, 762), (680, 762)], INK)
text(688, 762, "flow", 13.5, anchor="start")
arrow([(740, 762), (780, 762)], RED)
text(788, 762, "correction", 13.5, anchor="start")
arrow([(880, 762), (920, 762)], INK, True)
text(928, 762, "optional, off by default", 13.5, anchor="start")

heads = "".join(
    f'<marker id="h{c[1:]}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" '
    f'orient="auto"><path d="M0 0L10 5L0 10z" fill="{c}"/></marker>'
    for c in (TEAL, BLUE, AMBER, RED, INK)
)
OUT.write_text(
    f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
    f'font-family="Arial, Helvetica, sans-serif"><defs>{heads}</defs>'
    f'<rect width="{W}" height="{H}" fill="#FFF"/>' + "\n".join(parts) + "</svg>",
    encoding="utf-8",
)
