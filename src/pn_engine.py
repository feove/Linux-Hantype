"""Pinyin candidate engine for Linux-Hantype.

This version keeps the original overlapping-bigram decoder and adds a
4-syllable 2+2 composition strategy. A low-frequency boundary bigram is
used as *soft evidence*, not a hard condition for generating a suggestion.
"""

import math
from dataclasses import dataclass
from itertools import islice

from data_manager import Data, String


class PinyinEngine:
    MAX_SUGGESTIONS = 3
    MAX_PATHS = 100
    MAX_BIGRAM_CANDIDATES = 50
    MAX_COMPOSITION_CANDIDATES = 50

    # Initial heuristics: tune against your test suite, not as probabilities.
    BRIDGE_WEIGHT = 0.10
    WORD_BONUS = 1.0

    @dataclass
    class Suggestion:
        hanzi: str
        score: float
        consumed: int
        is_word: bool = False

    def __init__(self, data: Data):
        self.data = data
        self.segmentations: list[str] = []
        self.suggestions: list[PinyinEngine.Suggestion] = []

    def top_score_bigrams(self, pinyin: str, hanzi: str) -> float:
        candidates = self.data.bigrams_dc.get(pinyin, {})
        frequency = candidates.get(hanzi, 0)
        return math.log1p(frequency)

    def add_pinyin(self, pinyin: str):
        self.segmentations.append(pinyin)

    def add_suggestion(
        self,
        hanzi: str,
        score: float,
        consumed: int,
        is_word: bool = False,
    ):
        self.suggestions.append(
            self.Suggestion(hanzi, score, consumed, is_word)
        )

    def syllables_counter(self) -> int:
        return len(self.segmentations)

    def segmentor(self, text: str):
        """Split continuous Pinyin into syllables (greedy longest match)."""
        self.segmentations.clear()

        dc = self.data.characters_dc
        size = len(text)
        i = 0
        max_pinyin_size = 6

        while i < size:
            inc = 1
            valid = False
            pinyin = ""
            key = text[i]

            for j in range(1, max_pinyin_size + 1):
                if key in dc:
                    inc = len(key)
                    pinyin = key
                    valid = True

                if i + j == size:
                    break

                key += text[i + j]

            if valid:
                self.add_pinyin(pinyin)

            i += inc

    def search_word(self, text: str) -> bool:
        """Look up complete Pinyin in the known-word dictionary."""
        words = self.data.words_dc.get(text, [])

        for hanzi in words:
            self.add_suggestion(
                hanzi=hanzi,
                score=0.0,
                consumed=self.syllables_counter(),
                is_word=True,
            )

        return bool(words)

    def one_syllable(self):
        key = self.segmentations[0]
        for hanzi in self.data.characters_dc.get(key, []):
            self.add_suggestion(hanzi, 0.0, 1)

    def two_syllables(self, text: str | None = None):
        bigram = (
            "".join(self.segmentations)
            if text is None else text
        )

        candidates = self.data.bigrams_dc.get(bigram, {})
        for hanzi, frequency in candidates.items():
            self.add_suggestion(hanzi, math.log1p(frequency), 2)

    def more_syllables(self):
        """Existing overlapping-bigram decoder; retained as one source."""
        seg = self.segmentations
        dc = self.data.bigrams_dc
        size = len(seg)

        if size < 3:
            return

        first_bigram = seg[0] + seg[1]
        paths = [
            (hanzi, math.log1p(freq))
            for hanzi, freq in islice(
                dc.get(first_bigram, {}).items(),
                self.MAX_BIGRAM_CANDIDATES,
            )
        ]

        if not paths:
            self.one_syllable()
            return

        consumed = 2

        for i in range(1, size - 1):
            bigram = seg[i] + seg[i + 1]
            candidates = dc.get(bigram, {})
            new_paths = []

            for text, score in paths:
                for next_hanzi, next_frequency in islice(
                    candidates.items(),
                    self.MAX_BIGRAM_CANDIDATES,
                ):
                    if text[-1] != next_hanzi[0]:
                        continue

                    new_paths.append((
                        text + next_hanzi[1],
                        score + math.log1p(next_frequency),
                    ))

            if not new_paths:
                break

            new_paths.sort(key=lambda path: path[1], reverse=True)
            paths = new_paths[:self.MAX_PATHS]
            consumed += 1

        for hanzi, score in paths:
            self.add_suggestion(hanzi, score, consumed)

    def score_two_chunks(self, hanzi: str) -> float:
        """Score a four-character candidate as 2+2 with a soft bridge.

        Internal evidence: syllables 0-1 and 2-3.
        Boundary evidence: syllables 1-2, weighted by BRIDGE_WEIGHT.
        Crucially, the bridge is fetched by exact key, not via top-50 slicing.
        A missing bridge contributes zero rather than disqualifying the path.
        """
        if len(self.segmentations) != 4 or len(hanzi) != 4:
            raise ValueError("score_two_chunks expects four syllables and Hanzi")

        seg = self.segmentations
        dc = self.data.bigrams_dc
        words = self.data.words_dc

        left_pinyin = seg[0] + seg[1]
        bridge_pinyin = seg[1] + seg[2]
        right_pinyin = seg[2] + seg[3]

        left_hanzi = hanzi[:2]
        bridge_hanzi = hanzi[1:3]
        right_hanzi = hanzi[2:]

        left_score = math.log1p(
            dc.get(left_pinyin, {}).get(left_hanzi, 0)
        )
        right_score = math.log1p(
            dc.get(right_pinyin, {}).get(right_hanzi, 0)
        )
        bridge_score = math.log1p(
            dc.get(bridge_pinyin, {}).get(bridge_hanzi, 0)
        )

        word_bonus = self.WORD_BONUS * (
            int(left_hanzi in words.get(left_pinyin, []))
            + int(right_hanzi in words.get(right_pinyin, []))
        )

        return (
            left_score
            + right_score
            + self.BRIDGE_WEIGHT * bridge_score
            + word_bonus
        )

    def compose_two_bigrams(self):
        """Generate 2+2 chunks without requiring a frequent bridge.

        Example: lao-shi + ni-hao -> 老师你好.
        Only applies to inputs containing exactly four syllables for now.
        """
        seg = self.segmentations
        if len(seg) != 4:
            return

        dc = self.data.bigrams_dc
        left_candidates = dc.get(seg[0] + seg[1], {})
        right_candidates = dc.get(seg[2] + seg[3], {})

        for left_hanzi in islice(
            left_candidates, self.MAX_COMPOSITION_CANDIDATES
        ):
            for right_hanzi in islice(
                right_candidates, self.MAX_COMPOSITION_CANDIDATES
            ):
                if len(left_hanzi) != 2 or len(right_hanzi) != 2:
                    continue

                hanzi = left_hanzi + right_hanzi
                self.add_suggestion(
                    hanzi=hanzi,
                    score=self.score_two_chunks(hanzi),
                    consumed=4,
                )

    def rank_suggestions(self):

        if self.syllables_counter() == 4:

            for suggestion in self.suggestions:

                if suggestion.consumed == 4 and len(suggestion.hanzi) == 4:

                    suggestion.score = self.score_two_chunks(suggestion.hanzi)

        self.suggestions.sort(
            key=lambda suggestion: (suggestion.is_word, suggestion.score),
            reverse=True,
        )

        unique = []
        seen = set()

        for suggestion in self.suggestions:
            key = (suggestion.hanzi, suggestion.consumed)
            if key in seen:
                continue

            seen.add(key)
            unique.append(suggestion)
            if len(unique) == self.MAX_SUGGESTIONS:
                break

        self.suggestions = unique

    def suggestor(self, text: str):
        count = self.syllables_counter()
        if count == 0:
            return

        self.search_word(text)

        match count:
            case 1:
                self.one_syllable()
            case 2:
                self.two_syllables()
            case _:
                self.more_syllables()
                if count == 4:
                    self.compose_two_bigrams()

        self.rank_suggestions()

    def check(self, text: str):
        String.type_checker(text)
        text = String.apply_format(text)
        self.suggestions.clear()
        self.segmentor(text)
        self.suggestor(text)

    def print_segmentation(self):
        print(f"\n > Segmentation: {self.segmentations}")

    def print_suggestions(self):
        print("\n > Suggestions:\n")
        for i, suggestion in enumerate(self.suggestions, start=1):
            source = "WORD" if suggestion.is_word else "BIGRAM"
            print(
                f"\t#{i}. {suggestion.hanzi} "
                f"(score={suggestion.score:.3f}, "
                f"consumed={suggestion.consumed}, source={source})"
            )
