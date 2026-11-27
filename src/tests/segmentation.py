
#!/usr/bin/env python3

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from data_manager import Data
from pn_engine import PinyinEngine
import sources


class TestPinyinSegmentation(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        data = Data()
        data.fill_dictionnaries(sources.pathes)
        cls.pinyin_engine = PinyinEngine(data)

    def check_segmentation(self, text: str, expected: list[str]):
        self.pinyin_engine.segmentor(text)

        self.assertEqual(
            self.pinyin_engine.segmentations,
            expected,
            f"Segmentation failed for {text!r}"
        )

    def test_single_letter(self):
        self.check_segmentation("a", ["a"])

    def test_single_syllable(self):
        self.check_segmentation("ni", ["ni"])

    def test_six_letter_syllable(self):
        self.check_segmentation("zhuang", ["zhuang"])

    def test_nihao(self):
        self.check_segmentation("nihao", ["ni", "hao"])

    def test_zhongguo(self):
        self.check_segmentation("zhongguo", ["zhong", "guo"])

    def test_xuesheng(self):
        self.check_segmentation("xuesheng", ["xue", "sheng"])

    def test_zhuanghao(self):
        self.check_segmentation("zhuanghao", ["zhuang", "hao"])

    def test_nihaoma(self):
        self.check_segmentation("nihaoma", ["ni", "hao", "ma"])

    def test_woaini(self):
        self.check_segmentation("woaini", ["wo", "ai", "ni"])

    def test_woxihuanni(self):
        self.check_segmentation(
            "woxihuanni",
            ["wo", "xi", "huan", "ni"]
        )

    def test_zaoshanghao(self):
        self.check_segmentation(
            "zaoshanghao",
            ["zao", "shang", "hao"]
        )



    def test_ambiguous_segmentation(self):
        self.check_segmentation("xian", ["xian"])


    def test_empty_input(self):
        self.check_segmentation("", [])

    def test_invalid_input(self):

        self.check_segmentation("123", [])

    def test_segmentation_reset(self):
        self.check_segmentation("nihaoma", ["ni", "hao", "ma"])
        self.check_segmentation("zhongguo", ["zhong", "guo"])

    def test_reset_after_empty_input(self):
        self.check_segmentation("nihao", ["ni", "hao"])
        self.check_segmentation("", [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
