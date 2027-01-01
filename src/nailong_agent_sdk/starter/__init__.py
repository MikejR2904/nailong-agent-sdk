# Copyright (c) 2026 David Michael Indraputra

"""The short path: a model, instructions and a few tools, then ``await agent.run(prompt)``.

Everything here composes existing SDK parts. It adds no tool, permission or model of its own:
the caller hands over each one, and the full API underneath stays available.
"""

from __future__ import annotations

from .agent import Agent, Answer
from .cancel import CancelToken
from .check_basis import CheckBasis, CheckSupport, Independence, kinds_of_support
from .checks import OutputCheck
from .core_tools import CoreTools, core_tools
from .dev_tools import dev_tools
from .effects import EffectRecorder, EffectReport
from .forge import Forge, Reviewer, ToolProposal
from .handoffs import when_run_starts
from .holds import HeldCall, irreversible
from .hooks import AfterTool, BeforeTool, ToolEvent
from .mcp_tools import McpTools, connect_mcp
from .models import OPENAI_COMPATIBLE_BASE_URLS, ModelSetup, anthropic_messages, openai_chat
from .notebook_tools import notebook_tools
from .planner import Planner, PlannerError, PlanProposal, Role, TeamResult
from .redo_origin import OriginSuggestion
from .sessions import Session
from .skill_files import (
    SkillDefinition,
    discover_skills,
    load_skill_definition,
    render_skill,
    skill_context_of,
    skill_file_text,
)
from .skills import skill
from .status_record import StatusRecord
from .task_checks import (
    ReviewReply,
    TaskCheck,
    TaskReview,
    TaskVerdict,
    check_all,
    checked_by,
    review_with,
)
from .task_files import FileChange, TaskFiles
from .team_run import Containment, TaskOutcome, TeamControl
from .toolbox import ApprovalRequest, Approver, Decision, Refusal, Toolbox, ToolGroup
from .tools import FunctionTool, note_files_used, tool, writer_manifest
from .turn_notes import TurnNote, checked_note
from .unmentioned import UnmentionedResult
from .work_record import CommandRun, WorkRecord, work_record

__all__ = [
    "CheckBasis",
    "CheckSupport",
    "Independence",
    "kinds_of_support",
    "when_run_starts",
    "OriginSuggestion",
    "check_all",
    "checked_by",
    "UnmentionedResult",
    "CommandRun",
    "TurnNote",
    "WorkRecord",
    "checked_note",
    "work_record",
    "OPENAI_COMPATIBLE_BASE_URLS",
    "AfterTool",
    "Agent",
    "Answer",
    "ApprovalRequest",
    "Approver",
    "BeforeTool",
    "CancelToken",
    "CoreTools",
    "Decision",
    "EffectRecorder",
    "EffectReport",
    "FileChange",
    "Forge",
    "FunctionTool",
    "McpTools",
    "ModelSetup",
    "OutputCheck",
    "PlanProposal",
    "Planner",
    "PlannerError",
    "Refusal",
    "Reviewer",
    "Role",
    "Session",
    "Containment",
    "HeldCall",
    "ReviewReply",
    "StatusRecord",
    "TaskCheck",
    "TaskFiles",
    "TaskOutcome",
    "TaskReview",
    "TaskVerdict",
    "TeamControl",
    "irreversible",
    "review_with",
    "TeamResult",
    "ToolEvent",
    "ToolProposal",
    "ToolGroup",
    "Toolbox",
    "anthropic_messages",
    "connect_mcp",
    "core_tools",
    "dev_tools",
    "notebook_tools",
    "openai_chat",
    "skill",
    "SkillDefinition",
    "discover_skills",
    "load_skill_definition",
    "note_files_used",
    "render_skill",
    "skill_context_of",
    "skill_file_text",
    "tool",
    "writer_manifest",
]
