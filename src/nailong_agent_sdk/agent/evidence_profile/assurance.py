# Copyright (c) 2026 David Michael Indraputra

"""What a verified run was checked against, and what that check cannot catch."""

from __future__ import annotations

from typing import Literal

from ...foundations.contracts import StrictModel
from ...observability.signers import CheckpointSigner, HmacSha256Signer
from ...observability.sinks import CheckpointSink, FileCheckpointSink


class Assurance(StrictModel):
    """Where the checkpoints are kept and signed, and the changes that still pass unnoticed."""

    level: Literal["local", "witnessed"]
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
    recorder_readable: bool = False,
    timestamped: bool = False,
) -> Assurance:
    remote = (sink is not None and not isinstance(sink, FileCheckpointSink)) or recorder_readable
    shared_secret = isinstance(signer, HmacSha256Signer)
    cannot_catch = []
    if remote:
        cannot_catch.append("a witness or recorder operator who colludes with the writer")
        cannot_catch.append("records that were never sent to it")
    else:
        cannot_catch.append(
            "a process running as you: it can delete a run together with its checkpoints, and "
            "nothing then lists the run as missing"
        )
        if shared_secret:
            cannot_catch.append(
                "a rewritten ledger re-signed with the same secret, which is kept in your account"
            )
    if not timestamped:
        cannot_catch.append("backdating, because times are the writer's own clock")
    return Assurance(
        level="witnessed" if remote else "local",
        time="trusted-timestamp" if timestamped else "local-clock",
        store=(
            "are kept by a remote witness or recorder" if remote else "are kept on this machine"
        ),
        signing="a shared secret the verifier also holds" if shared_secret else "an asymmetric key",
        cannot_catch=cannot_catch,
    )
