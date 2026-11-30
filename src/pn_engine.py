"""Offline Pinyin candidate generation for Linux-Hantype.

The engine does not intercept keys or commit text. An IBus adapter owns the
composition buffer, dispatches keystrokes, and uses Suggestion.consumed when
committing a selected prefix. Ranking scores are heuristics, not probabilities.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from itertools import islice
from types import SimpleNamespace

from data_manager import Data, String

class PinyinEngine:
    MAX_SUGGESTIONS = 3
    MAX_PATHS = 100
    MAX_BIGRAM_CANDIDATES = 50
    MAX_WORD_CANDIDATES = 20
    MAX_CHARACTER_CANDIDATES = 20
    MAX_CHUNK_SYLLABLES = 4
    BRIDGE_WEIGHT = 0.10
    WORD_BONUS = 1.0

    @dataclass
    class Suggestion:
        hanzi: str
        score: float
        consumed: int
        is_word: bool = False

    def __init__(self, data: Data | SimpleNamespace):
        self.data = data
        self.segmentations: list[str] = []
        self.suggestions: list[PinyinEngine.Suggestion] = []
        self.unparsed: str = ""
        self.input_text: str = ""

    def top_score_bigrams(self, pinyin: str, hanzi: str) -> float:
        return math.log1p(self.data.bigrams_dc.get(pinyin, {}).get(hanzi, 0))

    def add_pinyin(self, pinyin: str):
        self.segmentations.append(pinyin)

    def add_suggestion(
        self, hanzi: str, score: float, consumed: int, is_word: bool = False
    ):
        if hanzi and math.isfinite(score) and consumed > 0:
            self.suggestions.append(self.Suggestion(hanzi, score, consumed, is_word))

    def syllables_counter(self) -> int:
        return len(self.segmentations)

    def segmentor(self, text: str):
        """Greedy longest match; preserve unmatched characters in ``unparsed``.

        This remains a heuristic: unseparated Pinyin can have ambiguous valid
        splits. The IME adapter must retain the ORIGINAL raw input as well.
        """
        if not isinstance(text, str):
            raise TypeError("segmentor expects a string")
        self.segmentations.clear()
        self.unparsed = ""
        dc = self.data.characters_dc
        i = 0
        while i < len(text):
            match = None
            for end in range(min(len(text), i + 6), i, -1):
                part = text[i:end]
                if part in dc:
                    match = part
                    break
            if match is None:
                self.unparsed += text[i]
                i += 1
            else:
                self.add_pinyin(match)
                i += len(match)

    def _pair_score(self, left: str, right: str, syllable_index: int) -> float:
        seg = self.segmentations
        key = seg[syllable_index] + seg[syllable_index + 1]
        return self.top_score_bigrams(key, left + right)

    def _chunk_score(self, hanzi: str, start: int, end: int) -> float:
        return sum(
            self._pair_score(hanzi[k], hanzi[k + 1], start + k)
            for k in range(end - start - 1)
        )

    def search_word(self, text: str) -> bool:
        """Generate exact full-word candidates; no absolute word priority."""
        count = len(self.segmentations)
        if count == 0:
            return False
        words = self.data.words_dc.get(text, [])
        for hanzi in islice(words, self.MAX_WORD_CANDIDATES):
            if len(hanzi) == count:
                self.add_suggestion(
                    hanzi, self._chunk_score(hanzi, 0, count) + self.WORD_BONUS,
                    count, True,
                )
        return bool(words)

    def one_syllable(self):
        if not self.segmentations:
            return
        key = self.segmentations[0]
        for hanzi in islice(
            self.data.characters_dc.get(key, []), self.MAX_CHARACTER_CANDIDATES
        ):
            if len(hanzi) == 1:
                self.add_suggestion(hanzi, 0.0, 1)

    def two_syllables(self, text: str | None = None):
        if len(self.segmentations) < 2:
            return
        bigram = text if text is not None else "".join(self.segmentations[:2])
        for hanzi, freq in islice(
            self.data.bigrams_dc.get(bigram, {}).items(),
            self.MAX_BIGRAM_CANDIDATES,
        ):
            if len(hanzi) == 2:
                self.add_suggestion(hanzi, math.log1p(freq), 2)

    def more_syllables(self):
        """Legacy overlapping-bigram beam; also exposes last valid prefix."""
        seg = self.segmentations
        if len(seg) < 3:
            return
        dc = self.data.bigrams_dc
        paths = [
            (hanzi, math.log1p(freq))
            for hanzi, freq in islice(
                dc.get(seg[0] + seg[1], {}).items(), self.MAX_BIGRAM_CANDIDATES
            )
            if len(hanzi) == 2
        ]
        if not paths:
            return
        consumed = 2
        for i in range(1, len(seg) - 1):
            candidates = list(islice(
                dc.get(seg[i] + seg[i + 1], {}).items(),
                self.MAX_BIGRAM_CANDIDATES,
            ))
            extended = [
                (hanzi + pair[1], score + math.log1p(freq))
                for hanzi, score in paths
                for pair, freq in candidates
                if len(pair) == 2 and hanzi[-1] == pair[0]
            ]
            if not extended:
                break
            extended.sort(key=lambda item: item[1], reverse=True)
            paths = extended[:self.MAX_PATHS]
            consumed += 1
        for hanzi, score in paths:
            self.add_suggestion(hanzi, score, consumed)

    def score_two_chunks(self, hanzi: str) -> float:
        """Compatibility helper: score a 2+2 split with a soft bridge."""
        if len(self.segmentations) != 4 or len(hanzi) != 4:
            raise ValueError("score_two_chunks expects four syllables and Hanzi")
        left = self._chunk_score(hanzi[:2], 0, 2)
        right = self._chunk_score(hanzi[2:], 2, 4)
        bridge = self.BRIDGE_WEIGHT * self._pair_score(hanzi[1], hanzi[2], 1)
        seg = self.segmentations
        words = self.data.words_dc
        bonus = self.WORD_BONUS * (
            (hanzi[:2] in words.get(seg[0] + seg[1], []))
            + (hanzi[2:] in words.get(seg[2] + seg[3], []))
        )
        return left + right + bridge + bonus

    def compose_two_bigrams(self):
        """Preserved public method; generalized chunk composition supersedes it."""
        if len(self.segmentations) == 4:
            self.compose_chunks()

    def _tokens(self, start: int, end: int):
        """Generate (Hanzi, internal score, recognized word) for a span."""
        seg = self.segmentations
        width = end - start
        key = "".join(seg[start:end])
        merged: dict[str, tuple[float, bool]] = {}

        if width == 1:
            for hanzi in islice(
                self.data.characters_dc.get(key, []),
                self.MAX_CHARACTER_CANDIDATES,
            ):
                if len(hanzi) == 1:
                    merged[hanzi] = (0.0, False)
        elif width == 2:
            for hanzi, count in islice(
                self.data.bigrams_dc.get(key, {}).items(),
                self.MAX_BIGRAM_CANDIDATES,
            ):
                if len(hanzi) == 2:
                    merged[hanzi] = (math.log1p(count), False)

        for hanzi in islice(
            self.data.words_dc.get(key, []), self.MAX_WORD_CANDIDATES
        ):
            if len(hanzi) != width:
                continue
            value = self._chunk_score(hanzi, start, end) + self.WORD_BONUS
            prior = merged.get(hanzi)
            merged[hanzi] = (max(prior[0], value) if prior else value, True)

        return [(hanzi, score, is_word) for hanzi, (score, is_word) in merged.items()]

    def compose_chunks(self):
        """Bounded word lattice: extend with 1–4-syllable chunks.

        Unlike character-overlap decoding, a low-frequency/missing boundary
        does not prevent combining two independently plausible chunks.
        """
        n = len(self.segmentations)
        if n < 2:
            return
        # index -> [(text, score, contains_known_word)]
        states: dict[int, list[tuple[str, float, bool]]] = {0: [("", 0.0, False)]}
        token_cache: dict[tuple[int, int], list] = {}
        for start in range(n):
            paths = states.get(start, [])
            if not paths:
                continue
            for end in range(start + 1, min(n, start + self.MAX_CHUNK_SYLLABLES) + 1):
                key = (start, end)
                if key not in token_cache:
                    token_cache[key] = self._tokens(start, end)
                tokens = token_cache[key]
                if not tokens:
                    continue
                pool = states.setdefault(end, [])
                for text, score, used_word in paths:
                    for chunk, chunk_score, is_word in tokens:
                        bridge = (
                            self.BRIDGE_WEIGHT * self._pair_score(text[-1], chunk[0], start - 1)
                            if text else 0.0
                        )
                        pool.append((
                            text + chunk, score + chunk_score + bridge,
                            used_word or is_word,
                        ))
                # Keep the beam bounded *during* expansion.
                pool.sort(key=lambda path: path[1], reverse=True)
                del pool[self.MAX_PATHS:]

        for consumed, paths in states.items():
            if consumed == 0:
                continue
            for hanzi, score, is_word in paths:
                self.add_suggestion(hanzi, score, consumed, is_word)

    def rank_suggestions(self):
        count = self.syllables_counter()
        best: dict[tuple[str, int], PinyinEngine.Suggestion] = {}
        for suggestion in self.suggestions:
            if not (1 <= suggestion.consumed <= count):
                continue
            if len(suggestion.hanzi) != suggestion.consumed:
                continue
            if not math.isfinite(suggestion.score):
                continue
            # Give all full 4-syllable candidates the same 2+2 score.
            # Otherwise a full-strength overlapping bridge unfairly wins
            # against a softly weighted word-boundary composition.
            if count == 4 and suggestion.consumed == 4:
                suggestion.score = self.score_two_chunks(suggestion.hanzi)
            key = (suggestion.hanzi, suggestion.consumed)
            existing = best.get(key)
            if existing is None or suggestion.score > existing.score:
                best[key] = suggestion
            elif existing and suggestion.is_word:
                existing.is_word = True

        full = sorted(
            (s for s in best.values() if s.consumed == count),
            key=lambda s: s.score, reverse=True,
        )
        partial = sorted(
            (s for s in best.values() if s.consumed < count),
            key=lambda s: (s.consumed, s.score), reverse=True,
        )
        if count >= 3 and full and partial and self.MAX_SUGGESTIONS > 1:
            # Guarantee a usable prefix candidate without losing the best full.
            self.suggestions = full[:self.MAX_SUGGESTIONS - 1] + partial[:1]
        else:
            self.suggestions = (full + partial)[:self.MAX_SUGGESTIONS]

    def suggestor(self, text: str):
        count = self.syllables_counter()
        if count == 0:
            return
        # An incomplete/malformed input may have a usable prefix. Suggestions
        # are explicitly partial and the IBus adapter keeps the full raw buffer.
        complete = not self.unparsed
        if complete:
            self.search_word(text)
        if count == 1:
            self.one_syllable()
        else:
            self.two_syllables("".join(self.segmentations[:2]))
            if count > 2:
                self.more_syllables()
            self.compose_chunks()
        self.rank_suggestions()

    def check(self, text: str):
        String.type_checker(text)
        formatted = String.apply_format(text)
        self.input_text = formatted
        self.suggestions.clear()
        self.segmentor(formatted)
        self.suggestor(formatted)

    def print_segmentation(self):
        print(f"\n > Segmentation: {self.segmentations}")
        if self.unparsed:
            print(f" > Unparsed input: {self.unparsed!r}")

    def print_suggestions(self):
        print("\n > Suggestions:\n")
        for i, suggestion in enumerate(self.suggestions, 1):
            source = "WORD" if suggestion.is_word else "BIGRAM/CHAR"
            print(
                f"\t#{i}. {suggestion.hanzi} "
                f"(score={suggestion.score:.3f}, "
                f"consumed={suggestion.consumed}, source={source})"
            )
