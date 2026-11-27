"""Integration tests for Linux-Hand's PinyinEngine suggestions.

Place at: tests/test_suggestions.py
Run from the project root:
    python -m unittest discover -s tests -p 'test_suggestions.py' -v

Uses the real JSON dictionaries. Loading bigrams.json may take time and RAM.
An expected phrase missing from the top 3 is reported as a ranking observation,
not automatically treated as a failing program test.
"""

import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from data_manager import Data
from pn_engine import PinyinEngine
import sources as sc


# (Pinyin input, phrase we'd like the IME to suggest)
TEST_CASES = [
    # One syllable
    ("ni", "你"),
    ("hao", "好"),
    ("ma", "吗"),
    ("zhong", "中"),
    ("e", "饿"),
    # Two syllables
    ("nihao", "你好"),
    ("laoshi", "老师"),
    ("zhongguo", "中国"),
    ("xuesheng", "学生"),
    ("haoma", "好吗"),
    ("xiexie", "谢谢"),
    ("shide", "是的"),
    ("zhende", "真的"),
    ("pengyou", "朋友"),
    # Three or more syllables
    ("nihaoma", "你好吗"),
    ("woaini", "我爱你"),
    ("woxihuan", "我喜欢"),
    ("woxihuanni", "我喜欢你"),
    ("zaoshanghao", "早上好"),
]


class TestSuggestions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = Data()
        data.fill_dictionnaries(sc.pathes)
        cls.engine = PinyinEngine(data)

    def test_candidates_and_report(self):
        """Exercise many real inputs and validate basic engine invariants."""
        print("\n" + "=" * 80)
        print("SUGGESTION REPORT — expected phrase is diagnostic, not an assertion")
        print("=" * 80)

        for pinyin, expected in TEST_CASES:
            with self.subTest(pinyin=pinyin):
                self.engine.check(pinyin)
                suggestions = self.engine.suggestions
                segments = self.engine.segmentations

                self.assertLessEqual(len(suggestions), self.engine.MAX_SUGGESTIONS)
                self.assertEqual(
                    len({(s.hanzi, s.consumed) for s in suggestions}),
                    len(suggestions),
                    "Duplicate suggestion found",
                )
                scores = [(s.is_word, s.score) for s in suggestions]
                self.assertEqual(scores, sorted(scores, reverse=True))

                for s in suggestions:
                    self.assertIsInstance(s.hanzi, str)
                    self.assertTrue(s.hanzi)
                    self.assertTrue(math.isfinite(s.score))
                    self.assertGreaterEqual(s.consumed, 1)
                    self.assertLessEqual(s.consumed, len(segments))
                    self.assertEqual(len(s.hanzi), s.consumed)

                rank = next(
                    (i for i, s in enumerate(suggestions, 1) if s.hanzi == expected),
                    None,
                )
                status = f"FOUND #{rank}" if rank else "NOT IN TOP 3"
                print(f"\nInput: {pinyin:<17} Segmentation: {segments}")
                print(f"Target: {expected} -> {status}")
                for idx, s in enumerate(suggestions, start=1):
                    source = "WORD" if s.is_word else "OTHER"
                    print(
                        f"  #{idx}. {s.hanzi:<9} score={s.score:8.3f} "
                        f"consumed={s.consumed} source={source}"
                    )

    def test_repeated_checks_reset_state(self):
        """Previous input must not contaminate the next one."""
        self.engine.check("nihao")
        self.engine.check("ma")
        self.assertEqual(self.engine.segmentations, ["ma"])
        self.assertTrue(all(s.consumed == 1 for s in self.engine.suggestions))

    def test_word_dictionary_priority(self):
        """A known word should outrank a non-word candidate in the current policy."""
        self.engine.check("laoshi")
        self.assertTrue(self.engine.suggestions)
        self.assertEqual(self.engine.suggestions[0].hanzi, "老师")
        self.assertTrue(self.engine.suggestions[0].is_word)

    def test_three_syllable_composition(self):
        """The overlap algorithm should create three-character candidates."""
        self.engine.check("nihaoma")
        self.assertTrue(any(s.consumed == 3 for s in self.engine.suggestions))


if __name__ == "__main__":
    unittest.main(verbosity=2)
