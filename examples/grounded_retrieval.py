# Copyright (c) 2026 David Michael Indraputra

"""Run provenance-grounded retrieval without an embedding provider or external service."""

from __future__ import annotations

from nailong_agent_sdk import (
    DeterministicLexicalRetrievalIndex,
    DocumentFormat,
    DocumentNode,
    DocumentNodeKind,
    DocumentTree,
    GroundedRetrievalService,
    RetrievalQuery,
    SourceRef,
)


def main() -> None:
    source = SourceRef(
        document_id="REQ-FUNC-001",
        relative_path="functional/requirements.md",
        source_hash="demo-source-hash",
        format=DocumentFormat.MD,
        location="line:2",
    )
    trees = [
        DocumentTree(
            document_id="REQ-FUNC-001",
            category="functional",
            title="Functional requirements",
            format=DocumentFormat.MD,
            relative_path="functional/requirements.md",
            source_hash="demo-source-hash",
            nodes=[
                DocumentNode(
                    node_id="line-2",
                    kind=DocumentNodeKind.TEXT,
                    source=source,
                    content="The accumulator exposes ready and valid handshake signals.",
                )
            ],
        )
    ]
    retrieval = GroundedRetrievalService(DeterministicLexicalRetrievalIndex())
    retrieval.index_snapshot("demo-snapshot-v1", trees)
    result = retrieval.retrieve(
        RetrievalQuery(
            snapshot_id="demo-snapshot-v1",
            query_text="ready handshake",
            allowed_categories=["functional"],
        )
    )
    verified = retrieval.resolve(result, trees)

    print(
        {
            "status": result.status,
            "candidate_node_ids": [candidate.node_id for candidate in result.candidates],
            "verified_nodes": [
                (node.node_id, node.source.relative_path, node.source.location)
                for node in verified.nodes
            ],
        }
    )


if __name__ == "__main__":
    main()
