#!/usr/bin/env python3
"""Integration and ranking-diagnostic tests for Linux-Hantype.

Project location: src/tests/suggestions.py
Run from the project root:
    PYTHONPATH=src python src/tests/suggestions.py
    ./tests.sh

Default: verify engine invariants and REPORT ranking quality without failing
on a missing expected phrase. This is intentional: the ranking system is still
under development.

To turn expected #1 rankings into failing regression tests:
    HANTYPE_STRICT_RANKING=1 PYTHONPATH=src python src/tests/suggestions.py

Uses the project's actual characters, words and bigrams dictionaries.
"""

import math
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from data_manager import Data
from pn_engine import PinyinEngine
import sources


# (input, desired Chinese text, expected Pinyin segmentation)
# Targets express desired IME behavior, NOT claims about current output.
TEST_CASES = {
    "Single syllables": [
        ("ni", "你", ["ni"]),
        ("hao", "好", ["hao"]),
        ("ma", "吗", ["ma"]),
        ("zhong", "中", ["zhong"]),
        ("e", "饿", ["e"]),
    ],
    "Two syllables / words": [
        ("nihao", "你好", ["ni", "hao"]),
        ("laoshi", "老师", ["lao", "shi"]),
        ("zhongguo", "中国", ["zhong", "guo"]),
        ("xuesheng", "学生", ["xue", "sheng"]),
        ("haoma", "好吗", ["hao", "ma"]),
        ("xiexie", "谢谢", ["xie", "xie"]),
        ("shide", "是的", ["shi", "de"]),
        ("zhende", "真的", ["zhen", "de"]),
        ("pengyou", "朋友", ["peng", "you"]),
        ("jintian", "今天", ["jin", "tian"]),
    ],
    "Three-syllable phrases": [
        ("nihaoma", "你好吗", ["ni", "hao", "ma"]),
        ("woaini", "我爱你", ["wo", "ai", "ni"]),
        ("woxihuan", "我喜欢", ["wo", "xi", "huan"]),
        ("zaoshanghao", "早上好", ["zao", "shang", "hao"]),
        ("xiexieni", "谢谢你", ["xie", "xie", "ni"]),
        ("zhongguoren", "中国人", ["zhong", "guo", "ren"]),
    ],
    "Multiple words / sentence boundaries": [
        ("woshilaoshi", "我是老师", ["wo", "shi", "lao", "shi"]),
        # Key regression: current top-50 'shini' lookup drops 师你.
        ("laoshinihao", "老师你好", ["lao", "shi", "ni", "hao"]),
        ("nihaolaoshi", "你好老师", ["ni", "hao", "lao", "shi"]),
        ("laoshinihaoma", "老师你好吗", ["lao", "shi", "ni", "hao", "ma"]),
        ("xiexielaoshi", "谢谢老师", ["xie", "xie", "lao", "shi"]),
        ("laoshixiexie", "老师谢谢", ["lao", "shi", "xie", "xie"]),
        ("nihaopengyou", "你好朋友", ["ni", "hao", "peng", "you"]),
        ("woshixuesheng", "我是学生", ["wo", "shi", "xue", "sheng"]),
        ("woaizhongguo", "我爱中国", ["wo", "ai", "zhong", "guo"]),
        ("woshizhongguoren", "我是中国人", ["wo", "shi", "zhong", "guo", "ren"]),
        ("zaoshanghaolaoshi", "早上好老师", ["zao", "shang", "hao", "lao", "shi"]),
        ("woxihuanxuexi", "我喜欢学习", ["wo", "xi", "huan", "xue", "xi"]),
        ("jintiannihao", "今天你好", ["jin", "tian", "ni", "hao"]),
    ],
    "Longer compositions": [
        ("woxihuanni", "我喜欢你", ["wo", "xi", "huan", "ni"]),
        ("woxihuanlaoshi", "我喜欢老师", ["wo", "xi", "huan", "lao", "shi"]),
    ],
}

STRICT_RANKING = os.environ.get("HANTYPE_STRICT_RANKING") == "1"


class TestSuggestions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = Data()
        data.fill_dictionnaries(sources.pathes)
        cls.engine = PinyinEngine(data)

    def assert_suggestions_valid(self):
        """Check correctness independently of any particular ranking formula."""
        suggestions = self.engine.suggestions
        count = len(self.engine.segmentations)

        self.assertLessEqual(len(suggestions), self.engine.MAX_SUGGESTIONS)
        self.assertEqual(
            len({(s.hanzi, s.consumed) for s in suggestions}),
            len(suggestions),
            "Duplicate (hanzi, consumed) suggestion",
        )

        for s in suggestions:
            self.assertIsInstance(s.hanzi, str)
            self.assertTrue(s.hanzi)
            self.assertTrue(math.isfinite(s.score))
            self.assertGreaterEqual(s.consumed, 1)
            self.assertLessEqual(s.consumed, count)
            self.assertEqual(
                len(s.hanzi), s.consumed,
                f"Unexpected suggestion length: {s.hanzi!r}",
            )

    def test_candidates_and_report(self):
        """Report expected ranks; use strict mode to enforce target #1."""
        total = first = top_three = missing = 0
        first_place_failures = []

        print("\n" + "=" * 82)
        print("HANTYPE SUGGESTION REPORT")
        print("Target rank is diagnostic unless HANTYPE_STRICT_RANKING=1")
        print("=" * 82)

        for category, cases in TEST_CASES.items():
            print(f"\n### {category} ###")

            for pinyin, target, expected_segments in cases:
                with self.subTest(input=pinyin):
                    total += 1
                    self.engine.check(pinyin)
                    seg = self.engine.segmentations
                    suggestions = self.engine.suggestions

                    self.assertEqual(
                        seg, expected_segments,
                        f"Unexpected segmentation for {pinyin!r}",
                    )
                    self.assert_suggestions_valid()

                    rank = next(
                        (i for i, s in enumerate(suggestions, 1)
                         if s.hanzi == target),
                        None,
                    )

                    if rank == 1:
                        first += 1
                        status = "TOP 1"
                    elif rank is not None:
                        top_three += 1
                        status = f"FOUND #{rank} (not first)"
                    else:
                        missing += 1
                        status = "MISSING from top 3"

                    if rank != 1:
                        first_place_failures.append((pinyin, target, rank))

                    print(f"\nInput: {pinyin}   Segments: {seg}")
                    print(f"Target: {target}   Result: {status}")
                    for i, s in enumerate(suggestions, 1):
                        source = "WORD" if getattr(s, "is_word", False) else "OTHER"
                        print(
                            f"  #{i}. {s.hanzi:<10} "
                            f"score={s.score:8.3f} "
                            f"consumed={s.consumed} source={source}"
                        )
                    if not suggestions:
                        print("  (no suggestions)")

        print("\n" + "=" * 82)
        print(f"CASES: {total} | TARGET #1: {first} | "
              f"TARGET #2/#3: {top_three} | MISSING: {missing}")
        print("=" * 82)

        if STRICT_RANKING:
            self.assertFalse(
                first_place_failures,
                "Targets not ranked #1: " + repr(first_place_failures),
            )

    def test_laoshinihao_boundary_diagnostic(self):
        """Identify whether the cross-word bigram is cut by the lookup limit."""
        dc = self.engine.data.bigrams_dc
        examples = (
            ("laoshi", "老师"),
            ("shini", "师你"),
            ("nihao", "你好"),
        )

        print("\n--- laoshinihao: required adjacent Hanzi pairs ---")
        limit = getattr(self.engine, "MAX_BIGRAM_CANDIDATES", None)
        for pinyin, hanzi in examples:
            candidates = dc.get(pinyin, {})
            rank = next(
                (idx for idx, word in enumerate(candidates, 1)
                 if word == hanzi),
                None,
            )
            frequency = candidates.get(hanzi)
            excluded = (
                rank is not None and limit is not None and rank > limit
            )
            print(
                f"{pinyin:<8} {hanzi} | "
                f"count={frequency if frequency is not None else 'MISSING'} "
                f"rank={rank if rank is not None else 'MISSING'} "
                f"cutoff={limit} excluded_by_cutoff={excluded}"
            )

        self.engine.check("laoshinihao")
        self.assertEqual(
            self.engine.segmentations, ["lao", "shi", "ni", "hao"]
        )
        self.assert_suggestions_valid()
        # Missing 老师你好 is currently a known limitation, not an assertion here.
        print("Target 老师你好 in top 3:", any(
            s.hanzi == "老师你好" for s in self.engine.suggestions
        ))

    def test_repeated_checks_reset_state(self):
        self.engine.check("laoshinihao")
        self.engine.check("ma")
        self.assertEqual(self.engine.segmentations, ["ma"])
        self.assertTrue(all(s.consumed == 1 for s in self.engine.suggestions))

    def test_recognized_word_is_generated(self):
        """Known words should be generated; their final order can change."""
        self.engine.check("laoshi")
        self.assertTrue(any(
            s.hanzi == "老师" and getattr(s, "is_word", False)
            for s in self.engine.suggestions
        ))

    def test_three_syllable_composition(self):
        self.engine.check("nihaoma")
        self.assert_suggestions_valid()
        self.assertTrue(any(s.consumed == 3 for s in self.engine.suggestions))

    def test_four_syllable_composition(self):
        self.engine.check("woxihuanni")
        self.assertEqual(
            self.engine.segmentations, ["wo", "xi", "huan", "ni"]
        )
        self.assert_suggestions_valid()
        self.assertTrue(any(s.consumed == 4 for s in self.engine.suggestions))


if __name__ == "__main__":
    unittest.main(verbosity=2)
