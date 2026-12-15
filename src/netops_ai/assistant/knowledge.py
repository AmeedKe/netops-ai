"""Offline, title-weighted lexical retrieval over the bundled technical guide."""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256
from importlib.resources import files
from math import log

from pydantic import BaseModel

# The reviewed text is returned verbatim to users, never used to plan tools.
_GUIDE_HASH = "10206270fa086f4958b32c7d7795f5fe5d063d9ffeb66b2b8910ef5484cc92c5"
_SOURCES = {
    "tcp": "https://www.rfc-editor.org/rfc/rfc9293",
    "dns": "https://www.rfc-editor.org/rfc/rfc1035",
    "icmp": "https://www.rfc-editor.org/rfc/rfc792",
    "ssh": "https://www.rfc-editor.org/rfc/rfc4252",
    "identity": "https://www.rfc-editor.org/rfc/rfc4253",
    "interfaces": "https://www.rfc-editor.org/rfc/rfc2863",
    "routing": "https://www.rfc-editor.org/rfc/rfc1812",
    "sonic": "https://github.com/sonic-net/SONiC/wiki/Architecture",
    "counters": "https://github.com/sonic-net/SONiC/wiki/Troubleshooting-Guide",
    "vs": "https://containerlab.dev/manual/kinds/sonic-vs/",
    "docker": "labs/docker/README.md",
    "linux": "labs/containerlab/README.md",
    "lab": "labs/containerlab/sonic/README.md",
}
_ALIASES = {
    "refuse": "refusal",
    "refused": "refusal",
    "refusing": "refusal",
    "refuses": "refusal",
    "timeouts": "timeout",
    "timed": "timeout",
    "resolve": "resolution",
    "resolving": "resolution",
    "lookup": "resolution",
    "nxdomain": "dns",
    "pings": "ping",
    "pinging": "ping",
    "icmp": "ping",
    "interfaces": "interface",
    "routing": "route",
    "routes": "route",
    "keys": "key",
    "ports": "port",
    "auth": "authentication",
    "login": "authentication",
    "failed": "failure",
    "failures": "failure",
    "fails": "failure",
}
_STOP = set(
    "a an the and or what when why is are do does can you my i it has how about of in on "
    "for to from with please run check show me help explain troubleshoot device current "
    "this that which have if be by should would could not no as at was".split()
)


def terms(text: str) -> set[str]:
    normalized = re.sub(r"\b(?:time[sd]?|timing)[\s_-]+out\b", "timeout", text.lower())
    return {
        _ALIASES.get(t, t)
        for t in re.findall("[a-z0-9]+", normalized)
        if len(t) > 1 and t not in _STOP
    }


class Citation(BaseModel):
    id: str
    title: str
    reference: str


@dataclass(frozen=True)
class Chunk:
    citation: Citation
    text: str
    step: str


def load_guide() -> list[Chunk]:
    with files(__package__).joinpath("guide.md").open("r", encoding="utf-8") as stream:
        text = stream.read(16_385).strip()
    if sha256(text.encode()).hexdigest() != _GUIDE_HASH:
        return []  # Fail closed on unexpected or edited reference text.
    chunks = []
    for section in text.split("\n## ")[1:]:
        header, body = section.split("\n", 1)
        key, title = header.split(" | ")
        paragraph, step = body.strip().split("\n\n")
        reference = _SOURCES[key.split("-")[0]]
        chunks.append(Chunk(Citation(id=key, title=title, reference=reference), paragraph, step))
    return chunks


class KnowledgeIndex:
    """Immutable after startup. A search never reads caller-selected paths or URLs."""

    def __init__(self) -> None:
        self.chunks = load_guide()
        self.postings: dict[str, dict[int, int]] = defaultdict(dict)
        for index, chunk in enumerate(self.chunks):
            title = terms(chunk.citation.title)
            for token in title | terms(chunk.text + " " + chunk.step):
                self.postings[token][index] = 4 if token in title else 1

    def search(self, query: str, focus: str = "") -> list[Chunk]:
        scores: Counter[int] = Counter()
        preferred = terms(focus)
        for token in sorted(terms(query[:512])):
            matches = self.postings.get(token, {})
            weight = log(1 + len(self.chunks) / (1 + len(matches)))
            for index, boost in matches.items():
                scores[index] += weight * boost * (2 if token in preferred else 1)
        if not scores:
            return []
        threshold = max(scores.values()) * 0.6
        hits = []
        remaining = 1500
        for index, score in scores.most_common(3):
            chunk = self.chunks[index]
            size = len(chunk.text) + len(chunk.step) + len(chunk.citation.title)
            if score >= threshold and size <= remaining:
                hits.append(chunk)
                remaining -= size
        return hits
