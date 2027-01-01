"""/assumptions: what was taken for granted, a second reader that finds more, and a person's say.

The agent states what it knows it assumed. What it did not notice has to be found from outside: the
small model reads the last turns for it, and a comparison without a model lists figures of the
last answer that stand in nothing the agent was given.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Literal

from nailong_agent_sdk.developer_tools import RuleExtractor
from nailong_agent_sdk.memory.context_projection import FileToolResultJournal
from nailong_agent_sdk.starter.sessions import runs_of
from nailong_agent_sdk.tools.requirement_support import segment
from pydantic import BaseModel, Field

from .assumptions import KINDS, Assumptions
from .measured import say_bounds
from .side_call import ask_small_model
from .turn_notes import turn_material

if TYPE_CHECKING:
    from .state import ReplState

TURNS_READ = 3
MOST_FOUND = 6
FIGURES_SHOWN = 8
Kind = Literal[
    "units",
    "limits",
    "tool",
    "check",
    "input",
    "interface",
    "environment",
    "goal",
    "cause",
    "other",
]
READER = (
    "You read what an agent did and look for what it took for granted and did not say. Name only "
    "things that are not stated as checked, that could be wrong, and that would cost work if they "
    "were. Leave out what the user asked for, what a command in the steps showed, and what is in "
    "already_written_down. quote is copied word for word from the agent's or the user's text and "
    "shows where the assumption is made. wrong_if says what would show that it is wrong. The kinds "
    "are: " + "; ".join(f"{name}: {what}" for name, what in KINDS.items()) + ". Give the most "
    f"costly first and at most {MOST_FOUND}; an empty list is a good answer."
)


class Found(BaseModel):
    text: str
    kind: Kind
    quote: str
    wrong_if: str
    rework_minutes: float = Field(gt=0, description="Work lost if it is wrong.")
    test_minutes: float = Field(ge=0, description="What a test would take.")


class Reply(BaseModel):
    assumptions: list[Found]


def find_assumptions(state: ReplState) -> tuple[list[dict[str, Any]], list[str]]:
    """What the second reader found and was written down, and why the rest was not."""

    kept = _kept(state)
    turns = state.session.turns[-TURNS_READ:]
    if not turns:
        raise ValueError("There is no turn to read yet.")
    known = [item["text"] for item in kept.listing()]
    reply, _ = ask_small_model(
        state,
        name="assumption-reader",
        instructions=READER,
        request="What was taken for granted here?",
        given={"turns": [turn_material(turn) for turn in turns], "already_written_down": known},
        reply=Reply,
    )
    said = " ".join(" ".join(f"{turn['prompt']} {turn['answer']}".split()) for turn in turns)
    added, refused = [], []
    for item in reply.assumptions[:MOST_FOUND]:
        quote = " ".join(item.quote.split())
        if not quote or quote not in said:
            refused.append(f"{item.text} (its quote is not in these turns)")
            continue
        made = kept.state(
            item.text,
            item.kind,
            item.wrong_if,
            rework_minutes=item.rework_minutes,
            test_minutes=item.test_minutes,
            found_by="reader",
            quote=quote,
        )
        if "already_stated_as" in made:
            refused.append(f"{item.text} (already written down as {made['id']})")
        else:
            added.append(made)
    return added, refused


def figures_from_nowhere(state: ReplState) -> list[str]:
    """Values of the last answer that stand in no question, earlier answer or tool result, and
    that do not follow from those by simple arithmetic."""

    turns = state.session.turns
    atoms = segment("answer.md", turns[-1]["answer"].encode("utf-8")) if turns else None
    if not atoms:
        return []
    given = [turn["prompt"] for turn in turns] + [turn["answer"] for turn in turns[:-1]]
    journal = FileToolResultJournal(state.config.workspace, read_only=True)
    for turn in turns:
        for run in runs_of(turn):
            given += [str(journal.read(handle)) for handle in journal.handles_of(run)]
    found = RuleExtractor(include_numbers=True).extract("", {"answer": atoms}, given)
    return list(dict.fromkeys(item.literal for item in found if item.literal))[:FIGURES_SHOWN]


def assumption_lines(kept: Assumptions, item: dict[str, Any]) -> list[str]:
    chance = kept.record().chance(item["kind"])
    lines = [
        f"{item['id']} [{item['status']}] {item['text']}",
        f"  kind: {item['kind']} ({KINDS[item['kind']]}); found by the {item['found_by']}",
        f"  wrong if: {item['wrong_if']}",
        f"  about {item['rework_minutes']:g} min lost if wrong, {item['test_minutes']:g} min to "
        f"test, {chance:.0%} likely wrong by the record of its kind",
    ]
    if "holds_if" in item:
        lines.append(f"  holds if {item['measure']} is {say_bounds(item['holds_if'])}")
    if item.get("quote"):
        lines.append(f'  read from: "{item["quote"]}"')
    for event in item["history"]:
        quote = f', from {event["tool"]}: "{event["quote"]}"' if event.get("quote") else ""
        lines.append(f"  {event['status']} by {event['by']}: {event['why']}{quote}")
    if item["relied_on_by"]:
        lines.append(f"  relied on by: {', '.join(item['relied_on_by'])}")
    return lines


def record_lines(kept: Assumptions) -> list[str]:
    record = kept.record()
    lines = []
    for kind, what in KINDS.items():
        here, elsewhere = record.here[kind], record.elsewhere[kind]
        if here[1] or elsewhere[1]:
            lines.append(
                f"{kind} ({what}): wrong {here[0]} of {here[1]} here, {elsewhere[0]} of "
                f"{elsewhere[1]} in other projects; next one {record.chance(kind):.0%} likely wrong"
            )
    if not lines:
        return ["No assumption has been tested yet."]
    return [*lines, f"How far kinds carry over between projects: {record.carries_over:.0%}"]


def assumptions_command(state: ReplState, arguments: list[str]) -> bool:
    kept, line = _kept(state), state.console.line
    verb, rest = (arguments[0], arguments[1:]) if arguments else ("", [])
    if not arguments:
        waiting = {item["id"]: item for item in kept.to_test()}
        for item in kept.listing():
            worth = waiting.get(item["id"])
            hint = f"; a test saves about {worth['saves_minutes']:g} min" if worth else ""
            line(f"  {item['id']} [{item['status']}] {item['text']}{hint}")
        if not kept.listing():
            line("  Nothing written down yet. /assumptions find looks for some in the last turns.")
    elif verb == "find" and not rest:
        _find(state)
    elif verb == "record" and not rest:
        for text in record_lines(kept):
            line(f"  {text}")
    elif verb in DECISIONS and rest:
        status = DECISIONS[verb]
        item = kept.decide(rest[0], status, " ".join(rest[1:]))
        line(f"  {item['id']} is {item['status']} now: {item['text']}")
        if status == "broken":
            fallout = kept.fallout(item)
            line(f"  rests on it: {', '.join(fallout['rests_on_it']) or 'nothing named'}")
            line(f"  {fallout['runs_in_doubt']} run(s) relied on it; their turns are marked.")
    elif len(arguments) == 1:
        for text in assumption_lines(kept, kept.get(verb)):
            line(f"  {text}")
    else:
        raise ValueError(f"Usage: {ASSUMPTION_HELP['assumptions'].split(':')[0]}")
    return True


def _find(state: ReplState) -> None:
    line = state.console.line
    added, refused = find_assumptions(state)
    for item in added:
        line(f"  {item['id']} [{item['kind']}] {item['assumption']}")
        line(f"    wrong if: {item['wrong_if']}")
    for text in refused:
        line(f"  not added: {text}")
    if not added and not refused:
        line("  The reader found nothing that was taken for granted in the last turns.")
    if figures := figures_from_nowhere(state):
        line(f"  In the last answer but in nothing the agent was given: {', '.join(figures)}")


def _kept(state: ReplState) -> Assumptions:
    if state.parts.assumptions is None:
        raise ValueError("This session keeps no assumptions.")
    return state.parts.assumptions


DECISIONS = {
    "broke": "broken",
    "held": "held",
    "accept": "accepted",
    "drop": "dropped",
    "reopen": "open",
}
ASSUMPTION_HELP = {
    "assumptions": (
        "/assumptions [find|record|ID|broke ID WHY|held ID|accept ID|drop ID|reopen ID]: "
        "what was taken for granted"
    )
}
ASSUMPTION_COMMANDS: dict[str, Callable[..., bool]] = {"assumptions": assumptions_command}
