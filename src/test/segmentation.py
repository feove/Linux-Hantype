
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

    def check_segmentation(self, text, expected):
        self.pinyin_engine.segmentor(text)
        self.assertEqual(
            self.pinyin_engine.segmentations,
            expected,
            f"Segmentation failed for {text!r}"
        )

    def test_segmentation_1(self):
        self.check_segmentation("nihao", ["ni", "hao"])

    def test_segmentation_2(self):
        self.check_segmentation("zhongguo", ["zhong", "guo"])

    def test_segmentation_3(self):
        self.check_segmentation("xuesheng", ["xue", "sheng"])

    def test_six_letter_syllable(self):
        self.check_segmentation("zhuang", ["zhuang"])

    def test_six_letter_sentence(self):
        self.check_segmentation("zhuanghao", ["zhuang", "hao"])

    def test_ambiguous_segmentation(self):
        self.check_segmentation("xian", ["xian"])

    def test_single_letter(self):
        self.check_segmentation("a", ["a"])

    def test_empty_input(self):
        self.check_segmentation("", [])

    def test_invalid_input(self):
        self.check_segmentation("xyz", ["invalid"])


if __name__ == "__main__":
    unittest.main()
