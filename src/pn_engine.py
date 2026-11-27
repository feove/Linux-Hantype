
import math
from dataclasses import dataclass
from itertools import islice

from data_manager import Data, String


class PinyinEngine:

    MAX_SUGGESTIONS = 3
    MAX_PATHS = 100
    MAX_BIGRAM_CANDIDATES = 50

    @dataclass
    class Suggestion:
        hanzi: str
        score: float
        consumed: int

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
        consumed: int
    ):
        self.suggestions.append(
            self.Suggestion(hanzi, score, consumed)
        )

    def syllables_counter(self) -> int:
        return len(self.segmentations)

    def segmentor(self, text: str):
        """Split continuous Pinyin into syllables."""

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
        words = self.data.words_dc.get(text, [])

        if not words:
            return False

        for hanzi in words:
            self.add_suggestion(
                hanzi=hanzi,
                score=0.0,
                consumed=self.syllables_counter()
            )

        return True

    def one_syllable(self):
        dc = self.data.characters_dc
        key = self.segmentations[0]

        characters = dc.get(key, [])

        for hanzi in characters:
            self.add_suggestion(
                hanzi=hanzi,
                score=0.0,
                consumed=1
            )

    def two_syllables(self, text: str | None = None):
        dc = self.data.bigrams_dc

        bigram = (
            "".join(self.segmentations)
            if text is None else text
        )

        candidates = dc.get(bigram, {})

        for hanzi, frequency in candidates.items():
            self.add_suggestion(
                hanzi=hanzi,
                score=math.log1p(frequency),
                consumed=2
            )

    def more_syllables(self):
        seg = self.segmentations
        dc = self.data.bigrams_dc
        paths = []

        size = len(seg)

        if size < 3:
            return

        bigram = seg[0] + seg[1]
        candidates = dc.get(bigram, {})

        for hanzi, frequency in islice(
            candidates.items(), self.MAX_BIGRAM_CANDIDATES
        ):
            paths.append(
                (hanzi, math.log1p(frequency))
            )

        if not paths:
            self.one_syllable()
            return

        consumed = 2


        for i in range(1, size - 1):

            bigram = seg[i] + seg[i + 1]
            candidates = dc.get(bigram, {})

            new_paths = []

            for hanzi, frequency in paths:

                tail = hanzi[-1]

                for next_hanzi, next_frequency in islice(
                    candidates.items(), self.MAX_BIGRAM_CANDIDATES
                ):

                    head = next_hanzi[0]

                    if head == tail:

                        new_tail = next_hanzi[1]

                        final_hanzi = hanzi + new_tail
                        final_frequency = (
                            frequency + math.log1p(next_frequency)
                        )

                        new_paths.append(
                            (final_hanzi, final_frequency)
                        )

            if not new_paths:
                break

            new_paths.sort(
                key=lambda path: path[1],
                reverse=True
            )

            paths = new_paths[:self.MAX_PATHS]
            consumed += 1


        for hanzi, frequency in paths:
            self.add_suggestion(
                hanzi=hanzi,
                score=frequency,
                consumed=consumed
            )

    def suggestor(self):
        count = self.syllables_counter()

        match count:
            case 0:
                return
            case 1:
                self.one_syllable()
            case 2:
                self.two_syllables()
            case _:
                self.more_syllables()

        self.suggestions.sort(
            key=lambda suggestion: suggestion.score,
            reverse=True
        )

        self.suggestions = self.suggestions[:self.MAX_SUGGESTIONS]

    def check(self, text: str):
        String.type_checker(text)
        text = String.apply_format(text)

        self.suggestions.clear()

        self.segmentor(text)
        self.suggestor()

    def print_segmentation(self):
        print(f"\n > Segmentation: {self.segmentations}")

    def print_suggestions(self):
        print("\n > Suggestions:\n")

        for i, suggestion in enumerate(self.suggestions, start=1):
            print(
                f"\t#{i}. {suggestion.hanzi} "
                f"(score={suggestion.score:.3f}, "
                f"consumed={suggestion.consumed})"
            )
