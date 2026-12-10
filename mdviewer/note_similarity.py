"""Local, punctuation-preserving comparisons for repeated observations."""

from dataclasses import dataclass


_BOILERPLATE = {
    "note", "notes", "todo", "to do", "meeting notes", "status", "status update",
    "observation", "observations", "untitled", "summary", "daily notes",
}


@dataclass(frozen=True)
class Fingerprint:
    words: tuple[str, ...]
    triples: frozenset[tuple[str, str, str]]


def fingerprint(body: str) -> Fingerprint:
    lines = body.casefold().strip().splitlines()
    words = tuple(word for line in lines for word in line.split())
    generic = " ".join(words).lstrip("#").strip().rstrip(":")
    if not words or generic in _BOILERPLATE:
        return Fingerprint((), frozenset())
    # A heading shared by a template is insufficient evidence for a near match.
    prose = words
    if lines and lines[0].split(maxsplit=1)[0] in {"#", "##", "###", "####", "#####", "######"}:
        prose = tuple(word for line in lines[1:] for word in line.split())
    triples = frozenset(zip(prose, prose[1:], prose[2:])) if len(prose) >= 6 else frozenset()
    return Fingerprint(words, triples)


def score(left: Fingerprint, right: Fingerprint) -> float:
    if left.words and left.words == right.words:
        return 2.0  # Exact matches precede every near match, including Jaccard 1.
    if not left.triples or not right.triples:
        return 0.0
    shared = len(left.triples & right.triples)
    ratio = shared / (len(left.triples) + len(right.triples) - shared)
    return ratio if ratio >= .75 else 0.0


def similarity(left: str, right: str) -> float:
    return score(fingerprint(left), fingerprint(right))
