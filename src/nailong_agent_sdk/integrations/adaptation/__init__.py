# Copyright (c) 2026 David Michael Indraputra

"""Record agents built on another SDK so that the observability tools work on them.

Nothing in the rest of the SDK needs this package. The adapters are in the modules ``langgraph``,
``openai_agents`` and ``claude_agent``, each of which needs the SDK it is named after.
"""

from .coverage import Basis, Coverage, Sight, SupportLevel, declared_coverage
from .files import FileRead, FileRule, FileUse, FileWrite, file_rule
from .gate import CallRefused, Gate, ProposedCall, every, refusal_in
from .intake import Given, RunIntake, SentBy
from .results import ResultStatus
from .rules import ToolCapability, capability_gate, only_tools

__all__ = [
    "Basis",
    "CallRefused",
    "Coverage",
    "FileRead",
    "FileRule",
    "FileUse",
    "FileWrite",
    "Gate",
    "Given",
    "ProposedCall",
    "ResultStatus",
    "RunIntake",
    "SentBy",
    "Sight",
    "SupportLevel",
    "ToolCapability",
    "capability_gate",
    "declared_coverage",
    "every",
    "file_rule",
    "only_tools",
    "refusal_in",
]
