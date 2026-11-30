#!/usr/bin/env python3
"""Segmentation regression tests for Linux-Hantype."""

import random
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from data_manager import Data
from pn_engine import PinyinEngine
import sources

CASES = [
    ("", []), ("a", ["a"]), ("ni", ["ni"]),
    ("hao", ["hao"]), ("ma", ["ma"]),
    ("zhong", ["zhong"]), ("zhuang", ["zhuang"]),
    ("nihao", ["ni", "hao"]),
    ("zhongguo", ["zhong", "guo"]),
    ("xuesheng", ["xue", "sheng"]),
    ("zhuanghao", ["zhuang", "hao"]),
    ("nihaoma", ["ni", "hao", "ma"]),
    ("woaini", ["wo", "ai", "ni"]),
    ("woxihuanni", ["wo", "xi", "huan", "ni"]),
    ("zaoshanghao", ["zao", "shang", "hao"]),
    ("laoshinihao", ["lao", "shi", "ni", "hao"]),
    ("woshizhongguoren", ["wo", "shi", "zhong", "guo", "ren"]),
    ("xian", ["xian"]),
]

class TestRealDictionarySegmentation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = Data()
        data.fill_dictionnaries(sources.pathes)
        cls.engine = PinyinEngine(data)

    def test_known_examples(self):
        for raw, expected in CASES:
            with self.subTest(text=raw):
                self.engine.segmentor(raw)
                self.assertEqual(self.engine.segmentations, expected)
                self.assertEqual(self.engine.unparsed, "")

    def test_invalid_characters_are_preserved(self):
        for raw in ("123", "###", "ni#hao", "ni hao", "ni9hao", "🙂"):
            with self.subTest(text=raw):
                self.engine.segmentor(raw)
                self.assertEqual(
                    sum(map(len, self.engine.segmentations)) + len(self.engine.unparsed),
                    len(raw),
                )
                if raw == "123":
                    self.assertEqual(self.engine.segmentations, [])
                    self.assertEqual(self.engine.unparsed, "123")

    def test_state_cleared_every_time(self):
        for raw, expected in (
            ("nihaoma", ["ni", "hao", "ma"]),
            ("", []), ("123", []),
            ("zhongguo", ["zhong", "guo"]), ("", []),
        ):
            with self.subTest(text=raw):
                self.engine.segmentor(raw)
                self.assertEqual(self.engine.segmentations, expected)

    def test_fuzz_conservation(self):
        rng = random.Random(20261130)
        alphabet = "abcdefghijklmnopqrstuvwxyz123_-"
        for _ in range(250):
            raw = "".join(rng.choice(alphabet) for _ in range(rng.randrange(0, 30)))
            self.engine.segmentor(raw)
            self.assertEqual(
                sum(map(len, self.engine.segmentations)) + len(self.engine.unparsed),
                len(raw),
            )
            for segment in self.engine.segmentations:
                self.assertIn(segment, self.engine.data.characters_dc)

class TestSyntheticSegmentation(unittest.TestCase):
    def setUp(self):
        self.engine = PinyinEngine(SimpleNamespace(
            characters_dc={k: ["字"] for k in ("a", "ab", "abc", "b", "c", "ni", "hao", "ma")},
            bigrams_dc={},
            words_dc={},
        ))

    def test_prefers_longest_valid_syllable(self):
        self.engine.segmentor("abc")
        self.assertEqual(self.engine.segmentations, ["abc"])
        self.assertEqual(self.engine.unparsed, "")

    def test_preserves_incomplete_suffix(self):
        self.engine.segmentor("nih")
        self.assertEqual(self.engine.segmentations, ["ni"])
        self.assertEqual(self.engine.unparsed, "h")

    def test_no_ignored_invalid_characters(self):
        self.engine.segmentor("ni!hao")
        self.assertEqual(self.engine.segmentations, ["ni", "hao"])
        self.assertEqual(self.engine.unparsed, "!")

    def test_rejects_non_string(self):
        with self.assertRaises(TypeError):
            self.engine.segmentor(None)

if __name__ == "__main__":
    unittest.main(verbosity=2)
