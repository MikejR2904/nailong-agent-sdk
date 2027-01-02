"""Running one turn: hooks, mentions, budget, checkpoint, the agent call, and the result."""

from __future__ import annotations

import dataclasses
import re
import threading
import time
from typing import Any

from nailong_agent_sdk.starter import (
    Answer,
    CancelToken,
    ModelSetup,
    WorkRecord,
    when_run_starts,
    work_record,
)
from nailong_agent_sdk.tools.supervisor import listening_to_command_output

from .closing import finish_now, is_finish_now, last_words, where_it_stands
from .cost import BudgetReached
from .events import Span
from .events import current as events_current
from .handing_over import history_room, unsaid_lines
from .keys import EscapeWatcher
from .live import BY_PERSON, MAIN
from .live_commands import handle_typed, release_pause
from .mentions import expand_mentions
from .project_state import CUT_OFF
from .state import ReplState
from .state_commands import begin, proposals_lines

NOTIFY_AFTER_SECONDS = 10.0


class PromptRefused(Exception):
    pass


def _watch_remote_cancel(console, token) -> threading.Event:
    done = threading.Event()
    asked = console.remote_cancel
    if asked is None:
        return done

    def watch() -> None:
        while not done.is_set():
            if asked.wait(0.1):
                token.cancel(BY_PERSON)
                return

    threading.Thread(target=watch, daemon=True).start()
    return done


async def _run_listening(state: ReplState, text: str, images, token, span=None) -> Answer:
    notice = state.doubts.notice(state)
    given: dict[str, Any] = {} if notice is None else {"found_wrong_since": notice}
    inquiries = state.parts.inquiries
    if inquiries is not None and (unfinished := inquiries.now()):
        given["unfinished_inquiries"] = unfinished
    assumptions = state.parts.assumptions
    if assumptions is not None and (untested := assumptions.to_test()):
        given["assumptions_worth_testing"] = untested
    if words := _said_before_it_was_stopped(state):
        given["you_were_stopped_after_writing"] = words
    helpers = state.parts.bg_agents
    if helpers is not None and state.parts.mode.value != "plan" and helpers.uncollected():
        given["background_agents_finished"] = helpers.uncollected()
    if standing := begin(state):
        given["project_now"] = standing
    marker = events_current.set(span) if span is not None else None
    kept, runs = state.parts.project_state, list[str]()

    def note_start(run_id: str) -> None:
        runs.append(run_id)
        if kept is not None and kept.room:
            kept.quietly(lambda: kept.began(run_id, state.asked))
            kept.note_shown(run_id, state.shown_of_state)

    def note_end(status: str) -> None:
        if kept is not None and runs:
            work = work_record(state.agent.services, runs[0])
            kept.quietly(lambda: kept.ended(runs[0], status, work))

    try:
        with (
            when_run_starts(note_start),
            listening_to_command_output(state.parts.renderer.command_output),
            state.builder.noting_what_it_was_given(state.agent),
        ):
            answer = await state.session.run(text, input=given, images=images, cancellation=token)
        note_end(str(answer.status))
        return answer
    except BaseException:
        note_end(CUT_OFF)
        raise
    finally:
        if marker is not None:
            events_current.reset(marker)


def _said_before_it_was_stopped(state: ReplState) -> str:
    turn = state.session.turns[-1] if state.session.turns else {}
    if turn.get("status", "completed") == "completed":
        return ""
    return last_words(state.config.workspace, turn.get("run_id"))


def _ask_for_the_report(state: ReplState, calls: int) -> None:
    from .stream_json import JsonStream

    try:
        state.agent.say(finish_now(calls))
    except ValueError:
        return
    if not isinstance(state.parts.renderer, JsonStream):
        said = "  The budget is nearly used up; the agent was asked to finish with a report."
        state.console.line(state.console.style(said, "yellow"))


def delegate_to_mentioned_agent(state: ReplState, prompt: str) -> str:
    if not prompt.startswith("@"):
        return prompt
    word, _, rest = prompt[1:].partition(" ")
    name = word.replace("-", "_")
    if name not in state.config.agents or not rest.strip() or (state.project / word).exists():
        return prompt
    return f"Hand this to the agent_{name} tool and report what it returns:\n\n{rest.strip()}"


def keep_unread_messages(state: ReplState, leftover: str) -> None:
    unread = [item for item in state.agent.inbox.drain() if not is_finish_now(item)]
    if unread:
        state.live.enqueue_first(unread)
        state.console.line(
            state.console.style(
                f"  {len(unread)} message(s) the agent did not read before it finished are queued.",
                "dim",
            )
        )
    state.typed_leftover = leftover


def run_turn(state: ReplState, prompt: str) -> Answer | None:
    console = state.console
    parts = state.parts
    parts.spending.check()
    if state.mode_dirty or state.builder.was_given_something_withdrawn(state.agent):
        switch_agent(state)
        state.mode_dirty = False
    state.doubts.tell(state)
    state.note_writer.write(state)
    if state.config.autocompact and state.session.history()["omitted_turns"] > 0:
        _autocompact(state)
    state.asked = prompt
    prompt = delegate_to_mentioned_agent(state, _after_prompt_hooks(state, prompt))
    expanded = expand_mentions(prompt, state.project)
    if not state.config.web and re.search(r"https?://", expanded.text):
        console.line(
            console.style(
                "  This message has a link and web access is off; /web on lets the agent fetch it.",
                "dim",
            )
        )
    images = [*state.first_images, *expanded.images]
    state.first_images = []
    if expanded.attached:
        console.line(console.style("  attached: " + ", ".join(expanded.attached), "dim"))
    token = CancelToken()
    parts.checkpoints.begin_turn()
    parts.repeat_guard.new_turn()
    parts.renderer.start_turn()
    started = time.monotonic()
    state.live.add(MAIN, "main agent", token, state.agent)
    stop_watching = _watch_remote_cancel(console, token)
    watcher = EscapeWatcher(
        console,
        lambda: token.cancel(BY_PERSON),
        state.keys if console.fancy else None,
        on_line=lambda line: handle_typed(state, line),
    )
    if parts.events is not None:
        parts.events.session_id = state.session.id
    turn = parts.events.start("turn.start") if parts.events is not None else None
    span = (
        Span(turn["trace_id"], turn["span_id"], turn["event_id"], agent_id="main") if turn else None
    )
    try:
        with (
            watcher,
            parts.spending.ends_with(token.cancel, lambda calls: _ask_for_the_report(state, calls)),
        ):
            answer = state.runner.run(_run_listening(state, expanded.text, images, token, span))
    except KeyboardInterrupt:
        token.cancel(BY_PERSON)
        console.stop_spinner()
        console.line("\nCancelled.")
        if turn is not None:
            parts.events.end(turn, "cancelled")
        return None
    except BaseException as error:
        if turn is not None:
            parts.events.end(turn, "error", error=f"{type(error).__name__}: {error}")
        raise
    finally:
        stop_watching.set()
        console.stop_spinner()
        state.live.remove(MAIN)
        state.parts.skill_scope.clear()
        release_pause(state)
        keep_unread_messages(state, watcher.leftover)
    ended_by = token.stopped_because
    if token.is_cancelled() and ended_by is not None and ended_by.code != BY_PERSON.code:
        stands = where_it_stands(state)
        reason = f"{ended_by.message}\n\n{stands}" if stands else ended_by.message
        answer = dataclasses.replace(answer, reason=reason)
    if token.is_cancelled() and parts.spending.used_up:
        console.line(console.style(parts.spending.told(), "yellow"))
    elif token.is_cancelled():
        console.line(console.style("Interrupted (Esc).", "yellow"))
    if turn is not None:
        parts.events.end(turn, "cancelled" if token.is_cancelled() else str(answer.status))
    parts.renderer.finish_turn(answer)
    state.last_answer = answer
    _report_created_files(state)
    _report_unsaid(state, answer)
    parts.spending.add(answer)
    state.turns_run += 1
    _after_turn_hooks(state, answer)
    if parts.exporter is not None:
        parts.exporter.after_turn()
    if (
        state.config.notify
        and console.interactive
        and time.monotonic() - started > NOTIFY_AFTER_SECONDS
    ):
        console.write("\a")
    return answer


def _report_unsaid(state: ReplState, answer: Answer) -> None:
    """Tell the user what the record of the turn has and its answer leaves out."""

    from .stream_json import JsonStream

    helpers = state.parts.bg_agents
    if isinstance(state.parts.renderer, JsonStream):
        return
    lines = proposals_lines(state)
    if answer.ok:
        work = WorkRecord.of(state.session.turns[-1].get("work"))
        lines += [f"Check this: {line}" for line in unsaid_lines(work, answer.text)]
    running = [] if helpers is None else helpers.running()
    if running:
        lines.append(
            f"Still working in the background: {', '.join(running)}. The agent hears of the result "
            "with your next message."
        )
    for line in lines:
        state.console.line(state.console.style(f"  {line}", "yellow"))


def _report_created_files(state: ReplState) -> None:
    from .stream_json import JsonStream

    if isinstance(state.parts.renderer, JsonStream):
        return
    created = state.parts.checkpoints.created()
    if not created:
        return
    shown = ", ".join(created[:8]) + (f" and {len(created) - 8} more" if len(created) > 8 else "")
    state.console.line(
        state.console.style(
            f"  created this turn and still there: {shown}  (/rewind removes them)", "yellow"
        )
    )


def small_setup(state: ReplState) -> ModelSetup:
    name = state.config.small_model
    if name and state.parts.model_for is not None:
        return state.parts.model_for(name)
    return state.setup


def ask_read_only(
    state: ReplState, prompt: str, *, small: bool = False, input: dict[str, Any] | None = None
) -> Answer:
    agent = state.builder.build(small_setup(state) if small else state.setup, "plan")
    try:
        state.parts.renderer.start_turn()
        return state.runner.run(agent.run(prompt, input=input))
    finally:
        agent.close()


def switch_agent(
    state: ReplState, *, setup: ModelSetup | None = None, mode: str | None = None
) -> None:
    if mode is not None:
        state.parts.mode.set(mode)
    if setup is not None:
        state.setup = setup
    previous = state.agent
    state.agent = state.builder.build(state.setup, state.parts.mode.value)
    state.session = state.agent.resume(state.session.id, **history_room(state.config))
    previous.close()


def _after_prompt_hooks(state: ReplState, prompt: str) -> str:
    lifecycle = state.parts.lifecycle
    if lifecycle is None or not lifecycle.has("prompt_submit"):
        return prompt
    results = state.runner.run(lifecycle.run("prompt_submit", prompt=prompt))
    extra = []
    for ok, output in results:
        if not ok:
            raise PromptRefused(f"A prompt_submit hook refused the message: {output[-300:]}")
        if output:
            extra.append(output)
    return prompt + ("\n\nFrom your hooks:\n" + "\n".join(extra) if extra else "")


def _after_turn_hooks(state: ReplState, answer: Answer) -> None:
    lifecycle = state.parts.lifecycle
    if lifecycle is not None and lifecycle.has("assistant_message") and answer.ok:
        state.runner.run(
            lifecycle.run("assistant_message", message=answer.text, session=state.session.id)
        )
    if lifecycle is not None and lifecycle.has("turn_end"):
        state.runner.run(
            lifecycle.run(
                "turn_end",
                turn_status=answer.status,
                session=state.session.id,
                steps=str(answer.steps),
            )
        )


def _autocompact(state: ReplState) -> None:
    from .compaction import compact_session

    try:
        covered, size = compact_session(state)
    except ValueError as error:
        state.console.line(f"  autocompact skipped: {error}")
        return
    state.console.line(f"  autocompacted {covered} turn(s) into a {size}-character summary")


__all__ = ["BudgetReached", "PromptRefused", "ask_read_only", "run_turn", "switch_agent"]
