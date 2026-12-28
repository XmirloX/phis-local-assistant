"""Incremental sentence boundaries for Ollama text streams."""
from __future__ import annotations

import re


_ABBREVIATIONS = {
    "a.c", "a.m", "art", "ca", "cap", "d.c", "dott", "dr", "ecc", "e.g", "etc",
    "fig", "ing", "i.e", "mr", "mrs", "ms", "n", "p.es", "pag", "prof", "sig",
    "sig.na", "sig.ra", "s.p.a", "s.r.l", "tel", "vol", "vs",
}
_TOKEN_BEFORE_PERIOD = re.compile(r"([A-Za-zÀ-ÖØ-öø-ÿ0-9]+(?:\.[A-Za-zÀ-ÖØ-öø-ÿ0-9]+)*\.)$")
_CLOSERS = frozenset("\"'’”»)]}")
_PUNCTUATION = frozenset(".!?…")


class SentenceStreamBuffer:
    """Keep incomplete text between token chunks; preserve decimals and abbreviations."""

    def __init__(self) -> None:
        self._pending = ""

    def feed(self, delta: str) -> list[str]:
        if delta:
            self._pending += delta
        return self._extract(final=False)

    def finish(self) -> list[str]:
        return self._extract(final=True)

    def _extract(self, *, final: bool) -> list[str]:
        sentences: list[str] = []
        while self._pending:
            boundary = self._find_boundary(final=final)
            if boundary is None:
                break
            sentence = self._pending[:boundary].strip()
            self._pending = self._pending[boundary:].lstrip()
            if sentence:
                sentences.append(sentence)
            if final and not self._pending:
                break
        return sentences

    def _find_boundary(self, *, final: bool) -> int | None:
        text = self._pending
        index = 0
        while index < len(text):
            char = text[index]
            if char not in _PUNCTUATION:
                index += 1
                continue

            if char == ".":
                if index + 1 < len(text) and text[index + 1] == ".":
                    index += 1
                    continue
                if (index > 0 and index + 1 < len(text)
                        and text[index - 1].isdigit() and text[index + 1].isdigit()):
                    index += 1
                    continue
                if self._is_abbreviation(text, index):
                    index += 1
                    continue

            end = index + 1
            while end < len(text) and text[end] in _PUNCTUATION:
                end += 1
            while end < len(text) and text[end] in _CLOSERS:
                end += 1

            if end == len(text):
                return end if final else None
            if text[end].isspace():
                return end
            index = end

        if final:
            return len(text)
        return None

    @staticmethod
    def _is_abbreviation(text: str, period_index: int) -> bool:
        prefix = text[:period_index + 1].rstrip()
        match = _TOKEN_BEFORE_PERIOD.search(prefix)
        if not match:
            return False
        token = match.group(1)[:-1].casefold()
        if token in _ABBREVIATIONS:
            return True
        # Initials and dotted initialisms such as "A. Rossi" and "U.S.A.".
        return bool(re.fullmatch(r"(?:[A-Za-zÀ-ÖØ-öø-ÿ]\.){1,5}", match.group(1)))
