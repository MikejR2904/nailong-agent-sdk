# Copyright (c) 2026 David Michael Indraputra

"""What a verified run was checked against, and what that check cannot catch."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Literal

from ...foundations.contracts import StrictModel
from ...observability.signers import CheckpointSigner, HmacSha256Signer
from ...observability.sinks import CheckpointSink, sink_custody

if TYPE_CHECKING:
    from .checks import EvidenceFinding


class Assurance(StrictModel):
    """Where the checkpoints are kept and signed, and the changes that still pass unnoticed.

    ``witnessed`` is given only for a copy outside the writer's hands that was compared with this
    run and agreed; ``unknown`` means no such copy was confirmed and none is known to be local.
    """

    level: Literal["local", "witnessed", "unknown"]
    time: Literal["local-clock", "trusted-timestamp"]
    store: str
    signing: str
    cannot_catch: list[str]

    def describe(self) -> str:
        return (
            f"assurance: {self.level} - checkpoints {self.store}, signed with {self.signing}, "
            f"times from the {self.time.replace('-', ' ')}"
        )


def assurance_of(
    sink: CheckpointSink | None,
    signer: CheckpointSigner | None,
    *,
    sink_verified: bool = False,
    recorder_verified: bool = False,
    timestamps_verified: bool = False,
) -> Assurance:
    custody = sink_custody(sink) if sink is not None else "unknown"
    witnessed = recorder_verified or (custody == "remote" and sink_verified)
    shared_secret = isinstance(signer, HmacSha256Signer)
    cannot_catch = []
    level: Literal["local", "witnessed", "unknown"]
    if witnessed:
        level, store = "witnessed", "are also held by a separate witness or recorder that agreed"
        cannot_catch.append("a witness or recorder operator who colludes with the writer")
        cannot_catch.append(
            "a witness or recorder that runs in the writer's own account: only you can tell that "
            "it does not"
        )
        cannot_catch.append("records that were never sent to it")
    elif custody == "local":
        level, store = "local", "are kept on this machine"
        cannot_catch.append(
            "a process running as you: it can delete a run together with its checkpoints, and "
            "nothing then lists the run as missing"
        )
    else:
        level = "unknown"
        store = (
            "are kept by a witness whose copy was not confirmed for this run"
            if custody == "remote"
            else "are kept somewhere that does not say who controls it"
        )
        cannot_catch.append(
            "a writer who controls that store: no independent copy was confirmed for this run"
        )
    if shared_secret and not witnessed:
        cannot_catch.append(
            "a rewritten ledger re-signed with the same secret, which is kept in your account"
        )
    if not timestamps_verified:
        cannot_catch.append("backdating, because times are the writer's own clock")
    if shared_secret:
        signing = "a shared secret the verifier also holds"
    elif signer is not None:
        signing = "an asymmetric key"
    else:
        signing = "the recorder's own key" if recorder_verified else "no key that was checked"
    return Assurance(
        level=level,
        time="trusted-timestamp" if timestamps_verified else "local-clock",
        store=store,
        signing=signing,
        cannot_catch=cannot_catch,
    )


def assurance_from(
    findings: Iterable[EvidenceFinding],
    sink: CheckpointSink | None,
    signer: CheckpointSigner | None,
) -> Assurance:
    """The assurance the checks of one run bear out, whatever was configured."""

    held = {item.check for item in findings if item.ok and item.standing is None}
    return assurance_of(
        sink,
        signer,
        sink_verified="run-heads" in held,
        recorder_verified={"recorder", "recorder-attestation"} <= held,
        timestamps_verified="timestamps" in held,
    )
