#!/usr/bin/env python3

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from data_manager import Data
from pinyin_engine import PinyinEngine
import sources


class TestPinyinSegmentation(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        data = Data()
        data.fill_dictionnaries(sources.pathes)
        cls.pinyin_engine = PinyinEngine(data)

    def test_segmentation_1(self):
        text = "nihao"
        segments = []

        self.pinyin_engine.segmentor(text, segments)

        expected = ["ni", "hao"]

        self.assertEqual(segments, expected, "Ni Hao test failed")
        print(segments)

    def test_segmentation_2(self):
        text = "zhongguo"
        segments = []

        self.pinyin_engine.segmentor(text, segments)

        expected = ["zhong", "guo"]

        self.assertEqual(segments, expected, "Zhong Guo test failed")
        print(segments)

    def test_segmentation_3(self):
        text = "xuesheng"
        segments = []

        self.pinyin_engine.segmentor(text, segments)

        expected = ["xue", "sheng"]

        self.assertEqual(segments, expected, "Xue Sheng test failed")
        print(segments)

    def test_six_letter_syllable(self):
        segments = []
        self.pinyin_engine.segmentor("zhuang", segments)
        self.assertEqual(segments, ["zhuang"])
        print(segments)

    def test_six_letter_sentence(self):
        segments = []
        self.pinyin_engine.segmentor("zhuanghao", segments)
        self.assertEqual(segments, ["zhuang", "hao"])
        print(segments)

    def test_ambiguous_segmentation(self):
        segments = []
        self.pinyin_engine.segmentor("xian", segments)
        self.assertEqual(segments, ["xian"])
        print(segments)

    def test_single_letter(self):
        segments = []
        self.pinyin_engine.segmentor("a", segments)
        self.assertEqual(segments, ["a"])
        print(segments)

    def test_empty_input(self):
        segments = []
        self.pinyin_engine.segmentor("", segments)
        self.assertEqual(segments, [])
        print(segments)

    def test_invalid_input(self):
        segments = []
        self.pinyin_engine.segmentor("xyz", segments)
        self.assertEqual(segments, ["invalid"])
        print(segments)

if __name__ == "__main__":
    unittest.main()
