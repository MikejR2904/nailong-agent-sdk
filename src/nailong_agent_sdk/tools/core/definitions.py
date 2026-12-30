# Copyright (c) 2026 David Michael Indraputra

"""Typed declarations for the governed core tool set."""

from __future__ import annotations

from typing import Any

from ...foundations.contracts import EpisodeKind, ToolConcurrency, ToolDefinition
from ...state.elastic import (
    ELASTIC_REQUEST_TOOL_NAME,
    MAX_ELASTIC_DEPENDENCIES,
    MAX_ELASTIC_HANDOFF_CHARS,
    MAX_ELASTIC_HANDOFF_TOTAL_CHARS,
)

_ARTIFACT_ID_HELP = "The artifact_id write_draft returned (sha256:...), not the file path."
_ATOM_HELP = "An atom path exactly as listed, starting with /."
_SUPPORT_HELP = "Requirement ids and the id of every assumption this atom depends on, or none."
_RESOLVES_HELP = "The id of the open question this assumption answers, not text."


def core_tool_definitions() -> list[ToolDefinition]:
    """Return typed declarations that a consumer may opt into in AgentDefinition.tools."""

    def definition(
        name: str, description: str, schema: dict[str, Any], *, write: bool = False
    ) -> ToolDefinition:
        return ToolDefinition(
            name=name,
            description=description,
            input_schema=schema,
            episode_kind=EpisodeKind.ACTION if write else EpisodeKind.EXPLORATORY,
            concurrency=ToolConcurrency.SERIAL if write else ToolConcurrency.PARALLEL_SAFE,
        )

    text_path = {
        "type": "object",
        "properties": {"path": {"type": "string"}},
        "required": ["path"],
        "additionalProperties": False,
    }
    return [
        definition(
            "read_file",
            "Read lines of a UTF-8 file below the governed run root; offset and limit choose them.",
            {
                **text_path,
                "properties": {
                    **text_path["properties"],
                    "offset": {"type": "integer", "minimum": 0},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 2000},
                },
            },
        ),
        definition(
            "glob",
            "List run-root paths matched by a relative glob; truncated says if there are more.",
            {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string"},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 5000},
                },
                "required": ["pattern"],
                "additionalProperties": False,
            },
        ),
        definition(
            "grep",
            "Search UTF-8 files below the run root using a regex; scan_truncated says that some "
            "files were not searched.",
            {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string"},
                    "file_glob": {"type": "string"},
                    "case_sensitive": {"type": "boolean"},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 2000},
                },
                "required": ["pattern"],
                "additionalProperties": False,
            },
        ),
        definition(
            "write_draft",
            "Write a declared draft output path.",
            {
                "type": "object",
                "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                "required": ["path", "content"],
                "additionalProperties": False,
            },
            write=True,
        ),
        definition(
            "edit_draft",
            "Apply an exact bounded replacement to a declared draft.",
            {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "old_text": {"type": "string"},
                    "new_text": {"type": "string"},
                    "replace_all": {"type": "boolean"},
                },
                "required": ["path", "old_text", "new_text"],
                "additionalProperties": False,
            },
            write=True,
        ),
        definition(
            "read_artifact",
            "Read an authorized immutable artifact.",
            {
                "type": "object",
                "properties": {"artifact_id": {"type": "string"}},
                "required": ["artifact_id"],
                "additionalProperties": False,
            },
        ),
        definition(
            "grep_artifact",
            "Find literal text in an authorized immutable artifact.",
            {
                "type": "object",
                "properties": {"artifact_id": {"type": "string"}, "needle": {"type": "string"}},
                "required": ["artifact_id", "needle"],
                "additionalProperties": False,
            },
        ),
        definition(
            "diff_declared_artifacts",
            "Diff two content-addressed artifact IDs.",
            {
                "type": "object",
                "properties": {
                    "base_artifact_id": {"type": "string"},
                    "draft_artifact_id": {"type": "string"},
                    "draft_occurrence_id": {"type": "string"},
                },
                "required": ["base_artifact_id", "draft_artifact_id"],
                "additionalProperties": False,
            },
        ),
        definition(
            "get_tool_result",
            "Read a bounded opaque tool-result handle.",
            {
                "type": "object",
                "properties": {
                    "handle_id": {"type": "string"},
                    "max_chars": {"type": "integer", "minimum": 64, "maximum": 20000},
                },
                "required": ["handle_id"],
                "additionalProperties": False,
            },
        ),
        definition(
            "web_fetch",
            "Fetch bounded public HTTP(S) content marked as untrusted evidence. "
            "An HTML page is returned as its readable text (scripts, styles and markup "
            "removed) with its title and up to 40 links; a long page is read in "
            "max_chars slices with page / next_page / total_pages, and raw=true returns "
            "the HTML source instead. "
            "A PDF URL (content-type application/pdf) is parsed and returned "
            "as many consecutive pages starting at 'page' as fit in max_chars "
            "(usually several pages per call, not just one): the response "
            "includes total_pages, pages_included (which pages this call's "
            "content actually covers), next_page (set only if pages remain), "
            "and images_found (any images on those pages, each with an "
            "image_ref). If next_page is set, call again with page=next_page "
            "to continue - do not assume one call covers an entire multi-page "
            "PDF. If text_truncated is true, the first page alone held more "
            "text than max_chars: omitted_chars were cut, and only a larger "
            "max_chars returns them.",
            {
                "type": "object",
                "properties": {
                    "url": {"type": "string"},
                    "max_chars": {"type": "integer", "minimum": 500, "maximum": 20000},
                    "raw": {
                        "type": "boolean",
                        "description": "Return the HTML source instead of readable text.",
                    },
                    "page": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 10000,
                        "description": (
                            "1-indexed page to start reading from: a PDF page, or "
                            "the max_chars slice of a long HTML page. Ignored for "
                            "other content. Defaults to 1; pass the previous "
                            "response's next_page to continue reading the same document."
                        ),
                    },
                },
                "required": ["url"],
                "additionalProperties": False,
            },
        ),
        definition(
            "render_pdf_page",
            "Render one page of a PDF URL as an image, capturing vector "
            "graphics, embedded raster images, and text exactly as a viewer "
            "would display them composited together - unlike web_fetch's "
            "text extraction, this also captures diagrams drawn with vector "
            "lines/boxes/arrows that are not stored as separate image "
            "objects. Returns image_ref, total_pages, and the rendered "
            "page's byte_count; pass image_ref to interpret_pdf_image to "
            "actually see what the page shows.",
            {
                "type": "object",
                "properties": {
                    "url": {"type": "string"},
                    "page": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 10000,
                        "description": "1-indexed page to render. Defaults to 1.",
                    },
                    "scale": {
                        "type": "number",
                        "minimum": 1.0,
                        "maximum": 4.0,
                        "description": (
                            "Rendering scale relative to the PDF's own point "
                            "size (1.0 = 72 DPI). Higher values give a "
                            "sharper, larger image at the cost of more "
                            "bytes. Defaults to 2.0."
                        ),
                    },
                },
                "required": ["url"],
                "additionalProperties": False,
            },
        ),
        definition(
            "web_search",
            "Search public web evidence; returned snippets are untrusted.",
            {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "max_results": {"type": "integer", "minimum": 1, "maximum": 10},
                },
                "required": ["query"],
                "additionalProperties": False,
            },
        ),
        definition(
            "sleep",
            "Pause a bounded number of seconds.",
            {
                "type": "object",
                "properties": {"seconds": {"type": "number", "minimum": 0, "maximum": 30}},
                "additionalProperties": False,
            },
        ),
        definition(
            "ask_human_question",
            "Ask the configured human responder a scoped question.",
            {
                "type": "object",
                "properties": {"question": {"type": "string"}},
                "required": ["question"],
                "additionalProperties": False,
            },
        ),
        definition(
            "brief",
            "Bound a textual summary without altering its claims.",
            {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "max_chars": {"type": "integer", "minimum": 20, "maximum": 2000},
                },
                "required": ["text"],
                "additionalProperties": False,
            },
        ),
        definition(
            "declare_support",
            "For an artifact you wrote, declare the goal the write served and what each of its "
            "atoms serves: requirement ids, ids of assumptions you declare with it, or none. Give "
            "only artifact_id to list its atoms, the requirements and the open questions.",
            {
                "type": "object",
                "properties": {
                    "artifact_id": {
                        "type": "string",
                        "description": _ARTIFACT_ID_HELP,
                    },
                    "goal": {"type": "string"},
                    "entries": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "atom": {
                                    "type": "string",
                                    "description": _ATOM_HELP,
                                },
                                "support": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                    "description": _SUPPORT_HELP,
                                },
                                "observations": {"type": "array", "items": {"type": "string"}},
                            },
                            "required": ["atom", "support"],
                            "additionalProperties": False,
                        },
                    },
                    "assumptions": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "id": {"type": "string"},
                                "resolves": {
                                    "type": "string",
                                    "description": _RESOLVES_HELP,
                                },
                                "text": {"type": "string"},
                                "alternatives": {"type": "array", "items": {"type": "string"}},
                                "consequence": {"type": "string"},
                            },
                            "required": ["id", "resolves", "text"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["artifact_id"],
                "additionalProperties": False,
            },
            write=True,
        ),
        definition(
            "declare_decision",
            "Before a consequential call, declare the decision: the goal it serves, the journal "
            "handles of the observations you relied on, the conclusion you drew (a subject and "
            "the value you settled on), the call you will make (tool and the arguments that "
            "identify its target) and how you expect it to end. Name in serves the requirement "
            "ids of the run's catalog the decision serves, and in assumes any choice the request "
            "left open that it settles (an id, the open question it resolves and the text). Make "
            "the call next; each declaration covers one call. To change a conclusion you already "
            "declared for the same subject, cite it in revises and cite an observation made "
            "after it.",
            {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_.-]{0,63}$"},
                    "goal": {"type": "string"},
                    "basis": {"type": "array", "items": {"type": "string"}},
                    "serves": {"type": "array", "items": {"type": "string"}},
                    "assumes": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "id": {"type": "string"},
                                "resolves": {
                                    "type": "string",
                                    "description": _RESOLVES_HELP,
                                },
                                "text": {"type": "string"},
                                "alternatives": {"type": "array", "items": {"type": "string"}},
                                "consequence": {"type": "string"},
                            },
                            "required": ["id", "resolves", "text"],
                            "additionalProperties": False,
                        },
                    },
                    "conclusion": {
                        "type": "object",
                        "properties": {
                            "subject": {"type": "string"},
                            "value": {"type": "string"},
                            "check": {"type": "string"},
                        },
                        "required": ["subject", "value"],
                        "additionalProperties": False,
                    },
                    "action": {
                        "type": "object",
                        "properties": {
                            "tool": {"type": "string"},
                            "arguments": {"type": "object"},
                        },
                        "required": ["tool"],
                        "additionalProperties": False,
                    },
                    "expect": {
                        "type": "object",
                        "properties": {
                            "status": {"enum": ["succeeded", "failed"]},
                            "check": {"type": "string"},
                        },
                        "additionalProperties": False,
                    },
                    "revises": {"type": "string"},
                },
                "required": ["id", "goal", "conclusion", "action"],
                "additionalProperties": False,
            },
            write=True,
        ),
        definition(
            "notebook_edit",
            "Edit a declared notebook JSON output without executing it.",
            {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "cell_index": {"type": "integer", "minimum": 0, "maximum": 2000},
                    "new_source": {"type": "string"},
                    "mode": {"enum": ["replace", "append"]},
                },
                "required": ["path", "new_source"],
                "additionalProperties": False,
            },
            write=True,
        ),
        definition(
            "run_registered_command",
            "Execute one policy-approved named supervisor template; no raw command is accepted.",
            {
                "type": "object",
                "properties": {"template_name": {"type": "string"}},
                "required": ["template_name"],
                "additionalProperties": False,
            },
            write=True,
        ),
        definition(
            ELASTIC_REQUEST_TOOL_NAME,
            "Queue one extra exploration node for the controller. It runs after this task "
            "finishes, inherits this task's authority and cannot see more than this task can; "
            "a join node then resumes this task with every exploration result. The join node "
            "and the requests of tasks running at the same time count against the plan's "
            "elastic capacity. A request that exceeds that capacity is refused here, or held for "
            "a controller decision when this task ends if the binding allows it and a grant "
            "could still fit it. The join node resumes this task with its task text and the "
            "exploration results, not with this conversation, so put anything it must remember "
            "in handoff.",
            {
                "type": "object",
                "properties": {
                    "request_id": {
                        "type": "string",
                        "pattern": "^[A-Za-z0-9]([A-Za-z0-9._-]{0,126}[A-Za-z0-9_-])?$",
                        "description": "Unique within this task; letters, digits, '.', '_', '-'.",
                    },
                    "scope": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": 2000,
                        "description": "The area the exploration is limited to.",
                    },
                    "instructions": {"type": "string", "minLength": 1, "maxLength": 8000},
                    "reason": {"type": "string", "minLength": 1, "maxLength": 2000},
                    "handoff": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": MAX_ELASTIC_HANDOFF_CHARS,
                        "description": "Notes for the join node that resumes this task, repeated "
                        "to it word for word; at most "
                        f"{MAX_ELASTIC_HANDOFF_TOTAL_CHARS} characters across this task's "
                        "requests.",
                    },
                    "dependencies": {
                        "type": "array",
                        "items": {"type": "string", "minLength": 1},
                        "uniqueItems": True,
                        "maxItems": MAX_ELASTIC_DEPENDENCIES,
                        "description": "Nodes this task already depends on whose results the "
                        "exploration also needs.",
                    },
                    "routing_refs": {
                        "type": "object",
                        "properties": {
                            "requirement_ids": {"type": "array", "items": {"type": "string"}},
                            "signal_ids": {"type": "array", "items": {"type": "string"}},
                            "task_ids": {"type": "array", "items": {"type": "string"}},
                            "schema_ids": {"type": "array", "items": {"type": "string"}},
                        },
                        "additionalProperties": False,
                    },
                },
                "required": ["request_id", "scope", "instructions", "reason"],
                "additionalProperties": False,
            },
            write=True,
        ),
    ]
