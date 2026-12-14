"""Local lexical retrieval and attribution. No external sources are fetched."""

import pytest

from netops_ai.assistant import knowledge
from netops_ai.assistant.knowledge import KnowledgeIndex


@pytest.mark.parametrize(
    ("query", "section", "reference"),
    [
        ("TCP connection refused", "tcp-refusal", "rfc9293"),
        ("DNS lookup failure", "dns-lookup", "rfc1035"),
        ("ping packet loss", "icmp-loss", "rfc792"),
        ("SSH authentication failed", "ssh-auth", "rfc4252"),
        ("SSH host key mismatch", "identity-key", "rfc4253"),
        ("NAT or missing default route", "routing-default", "rfc1812"),
        ("interface down and lost carrier", "interfaces-state", "rfc2863"),
        ("SONiC architecture syncd", "sonic-architecture", "SONiC/wiki/Architecture"),
        ("Docker Desktop SSH lab ports", "docker-ssh", "labs/docker/README.md"),
        ("SONiC VS port mapping", "vs-links", "kinds/sonic-vs/"),
    ],
)
def test_best_match_and_reference(query: str, section: str, reference: str) -> None:
    hit = KnowledgeIndex().search(query)[0]
    assert hit.citation.id == section
    assert hit.citation.reference.endswith(reference)
    assert hit.text and hit.step


def test_chunks_and_bounds() -> None:
    index = KnowledgeIndex()
    assert len({chunk.citation.id for chunk in index.chunks}) == len(index.chunks) == 16
    assert not index.search("astronomy telescope")
    assert not index.search(" " * 512 + "tcp")
    hits = index.search("tcp dns ssh ping sonic interface route lab")
    assert 1 <= len(hits) <= 3
    assert sum(len(c.text) + len(c.step) + len(c.citation.title) for c in hits) <= 1500


def test_unreviewed_content_is_not_served(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(knowledge, "_GUIDE_HASH", "unexpected")
    assert KnowledgeIndex().search("tcp") == []
