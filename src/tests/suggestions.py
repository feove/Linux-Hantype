#!/usr/bin/env python3
"""Linux-Hantype candidate tests: deterministic invariants + corpus diagnostics.

Run: PYTHONPATH=src python src/tests/suggestions.py
Optional: HANTYPE_STRICT_RANKING=1 PYTHONPATH=src python src/tests/suggestions.py

Corpus ranking targets are REPORTS unless strict mode is explicitly requested.
Synthetic tests are strict: failures indicate a correctness regression.
"""

import math
import os
import random
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from data_manager import Data
from pn_engine import PinyinEngine
import sources

STRICT = os.getenv("HANTYPE_STRICT_RANKING") == "1"

# Diagnosed in earlier project runs. These segmentation expectations are known
# from those runs; any new exploratory case has expected segmentation=None.
REPORT_CASES = {
    "Single syllables": [
        ("ni", "你", ["ni"]), ("hao", "好", ["hao"]),
        ("ma", "吗", ["ma"]), ("zhong", "中", ["zhong"]),
        ("e", "饿", ["e"]),
    ],
    "Two syllables": [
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
    "Three syllables": [
        ("nihaoma", "你好吗", ["ni", "hao", "ma"]),
        ("woaini", "我爱你", ["wo", "ai", "ni"]),
        ("woxihuan", "我喜欢", ["wo", "xi", "huan"]),
        ("zaoshanghao", "早上好", ["zao", "shang", "hao"]),
        ("xiexieni", "谢谢你", ["xie", "xie", "ni"]),
        ("zhongguoren", "中国人", ["zhong", "guo", "ren"]),
    ],
    "Multiple words": [
        ("woshilaoshi", "我是老师", ["wo", "shi", "lao", "shi"]),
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
        ("woxihuanni", "我喜欢你", ["wo", "xi", "huan", "ni"]),
        ("woxihuanlaoshi", "我喜欢老师", ["wo", "xi", "huan", "lao", "shi"]),
    ],
    "Additional everyday phrases (diagnostic only)": [
        ("nishishui", "你是谁", None),
        ("woshishui", "我是谁", None),
        ("wobuzhidao", "我不知道", None),
        ("wozhidao", "我知道", None),
        ("meiguanxi", "没关系", None),
        ("duibuqi", "对不起", None),
        ("zaijian", "再见", None),
        ("wanan", "晚安", None),
        ("zaoshang", "早上", None),
        ("nihaozhongguo", "你好中国", None),
        ("xiexienihao", "谢谢你好", None),
        ("laoshizaoshanghao", "老师早上好", None),
        ("woxihuanzhongguo", "我喜欢中国", None),
        ("jintianhenhao", "今天很好", None),
        ("woxiangxuezhongwen", "我想学中文", None),
    ],
}


def assert_valid(test, engine):
    suggestions = engine.suggestions
    segments = engine.segmentations
    test.assertLessEqual(len(suggestions), engine.MAX_SUGGESTIONS)
    test.assertEqual(len(suggestions), len({(s.hanzi, s.consumed) for s in suggestions}))
    for s in suggestions:
        test.assertTrue(isinstance(s.hanzi, str) and s.hanzi)
        test.assertTrue(math.isfinite(s.score))
        test.assertTrue(1 <= s.consumed <= len(segments))
        test.assertEqual(len(s.hanzi), s.consumed)
        test.assertIsInstance(s.is_word, bool)
    full = [s for s in suggestions if s.consumed == len(segments)]
    if full:
        test.assertEqual(suggestions[0].consumed, len(segments))


class TestRealDictionarySuggestions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = Data()
        data.fill_dictionnaries(sources.pathes)
        cls.engine = PinyinEngine(data)

    def test_report(self):
        first = other = missing = total = 0
        failures = []
        print("\n" + "=" * 78)
        print("HANTYPE RANKING REPORT — rankings diagnostic unless strict mode")
        print("=" * 78)
        for category, cases in REPORT_CASES.items():
            print("\n###", category)
            for pinyin, expected_hanzi, expected_seg in cases:
                with self.subTest(input=pinyin):
                    total += 1
                    self.engine.check(pinyin)
                    assert_valid(self, self.engine)
                    if expected_seg is not None:
                        self.assertEqual(self.engine.segmentations, expected_seg)
                    rank = next((i for i, s in enumerate(self.engine.suggestions, 1)
                                 if s.hanzi == expected_hanzi), None)
                    if rank == 1:
                        first += 1
                    elif rank is None:
                        missing += 1
                    else:
                        other += 1
                    if rank != 1:
                        failures.append((pinyin, expected_hanzi, rank))
                    preview = ", ".join(
                        f"{s.hanzi}({s.score:.2f};{s.consumed})"
                        for s in self.engine.suggestions
                    ) or "(none)"
                    print(f"{pinyin:<24} target={expected_hanzi:<8} "
                          f"rank={str(rank or '-'):>2}  {preview}")
        print(f"\nTOTAL {total} | #1 {first} | #2/#3 {other} | absent {missing}")
        if STRICT:
            self.assertEqual(failures, [], f"Non-first targets: {failures!r}")

    def test_expected_critical_regressions(self):
        # These are the original high-priority project acceptance examples.
        for raw, target in (
            ("nihao", "你好"),
            ("laoshi", "老师"),
            ("laoshinihao", "老师你好"),
        ):
            with self.subTest(input=raw):
                self.engine.check(raw)
                self.assertTrue(self.engine.suggestions)
                self.assertEqual(self.engine.suggestions[0].hanzi, target)

    def test_repeated_checks_never_leak(self):
        for raw in ("laoshinihao", "ma", "", "nihao", "e", ""):
            with self.subTest(input=raw):
                self.engine.check(raw)
                assert_valid(self, self.engine)
                if not raw:
                    self.assertEqual(self.engine.segmentations, [])
                    self.assertEqual(self.engine.suggestions, [])

    def test_boundary_is_soft_even_when_cut_off(self):
        dc = self.engine.data.bigrams_dc
        pair = dc.get("shini", {})
        print("\nCross-word 师你: count=", pair.get("师你"),
              "rank=", next((i for i, k in enumerate(pair, 1)
                              if k == "师你"), None))
        self.engine.check("laoshinihao")
        self.assertIn("老师你好", [s.hanzi for s in self.engine.suggestions])

    def test_incomplete_and_reset(self):
        # check() may normalize/reject punctuation; use valid alphabetic prefixes.
        for raw in ("n", "ni", "nih", "niha", "nihao", "nihaom", "nihaoma"):
            with self.subTest(input=raw):
                self.engine.check(raw)
                assert_valid(self, self.engine)
                self.assertEqual(self.engine.input_text, raw)
                self.assertEqual(
                    sum(map(len, self.engine.segmentations)) + len(self.engine.unparsed),
                    len(raw),
                )

    def test_deterministic_random_inputs_do_not_crash(self):
        rng = random.Random(17)
        syllables = ["ni", "hao", "ma", "lao", "shi", "wo", "ai", "zhong", "guo"]
        for _ in range(65):
            raw = "".join(rng.choice(syllables) for _ in range(rng.randint(1, 6)))
            with self.subTest(input=raw):
                self.engine.check(raw)
                assert_valid(self, self.engine)


class TestSyntheticCandidateAlgorithm(unittest.TestCase):
    """Small controlled corpus: results do not depend on Wikipedia counts."""

    def setUp(self):
        chars = {
            "ni": ["你", "尼"], "hao": ["好", "号"],
            "ma": ["吗", "妈"], "lao": ["老", "劳"],
            "shi": ["师", "是"], "wo": ["我"],
            "ai": ["爱"], "ren": ["人"],
        }
        bigrams = {
            "nihao": {"你好": 100, "尼号": 5},
            "haoma": {"好吗": 90, "号妈": 10},
            "laoshi": {"老师": 120, "老是": 10},
            # Deliberately NO 'shini' bridge!
            "woni": {"我你": 2},
            "woai": {"我爱": 80},
            "aini": {"爱你": 70},
            "shima": {"师吗": 2},
        }
        words = {
            "laoshi": ["老师"], "nihao": ["你好"],
            "woaini": ["我爱你"],
        }
        self.engine = PinyinEngine(SimpleNamespace(
            characters_dc=chars, bigrams_dc=bigrams, words_dc=words
        ))

    def run_raw(self, raw):
        # Avoid production input-normalization policy in deterministic tests;
        # test segmentation and candidate generation as separate boundaries.
        self.engine.suggestions.clear()
        self.engine.segmentor(raw)
        self.engine.suggestor(raw)
        assert_valid(self, self.engine)
        return self.engine.suggestions

    def test_four_character_composition_without_bridge(self):
        suggestions = self.run_raw("laoshinihao")
        self.assertEqual(suggestions[0].hanzi, "老师你好")
        self.assertEqual(suggestions[0].consumed, 4)

    def test_missing_bridge_does_not_crash_score(self):
        self.engine.segmentor("laoshinihao")
        value = self.engine.score_two_chunks("老师你好")
        self.assertGreater(value, 0)
        self.assertTrue(math.isfinite(value))

    def test_score_two_chunks_rejects_bad_length(self):
        self.engine.segmentor("nihaoma")
        with self.assertRaises(ValueError):
            self.engine.score_two_chunks("你好吗")

    def test_partial_candidate_available(self):
        suggestions = self.run_raw("nihaoma")
        self.assertTrue(any(s.hanzi == "你好吗" and s.consumed == 3 for s in suggestions))
        self.assertTrue(any(s.hanzi == "你好" and s.consumed == 2 for s in suggestions))

    def test_three_syllable_composition(self):
        suggestions = self.run_raw("woaini")
        self.assertEqual(suggestions[0].hanzi, "我爱你")

    def test_no_match_uses_character_fallback(self):
        # No consecutive bigram for lao+ren; two chars can still be combined.
        suggestions = self.run_raw("laoren")
        self.assertTrue(any(s.consumed == 2 for s in suggestions))

    def test_no_match_empty(self):
        self.assertEqual(self.run_raw(""), [])
        self.assertEqual(self.engine.segmentations, [])

    def test_unknown_suffix_is_retained(self):
        self.run_raw("nih")
        self.assertEqual(self.engine.unparsed, "h")
        self.assertEqual(self.engine.segmentations, ["ni"])

    def test_many_repeated_checks(self):
        for raw in ("laoshinihao", "ma", "", "nihaoma", "laoren", "ni") * 5:
            self.run_raw(raw)
            self.assertEqual(
                sum(map(len, self.engine.segmentations)) + len(self.engine.unparsed),
                len(raw),
            )

    def test_deduplication(self):
        self.run_raw("nihao")
        self.assertEqual(len(self.engine.suggestions),
                         len({(s.hanzi, s.consumed) for s in self.engine.suggestions}))

    def test_word_bonus_is_numeric_not_absolute(self):
        suggestions = self.run_raw("laoshi")
        self.assertEqual(suggestions[0].hanzi, "老师")
        self.assertGreater(suggestions[0].score, math.log1p(120))

    def test_isolated_invalid_string_has_no_candidates(self):
        self.assertEqual(self.run_raw("!!!"), [])
        self.assertEqual(self.engine.unparsed, "!!!")

    def test_five_syllables_not_restricted_to_two_plus_two(self):
        suggestions = self.run_raw("laoshinihaoma")
        self.assertTrue(any(s.consumed == 5 for s in suggestions))


if __name__ == "__main__":
    unittest.main(verbosity=2)
