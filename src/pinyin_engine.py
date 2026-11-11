

class PinyinEngine:

    def __init__(self, dictionary):
        self.dictionary = dictionary

    def search(self, pinyin: str):
        """Find Chinese characters matching Pinyin."""
        pass

    def suggest(self, pinyin: str):
        """Return ranked Chinese candidate words."""
        pass

    def segment(self, pinyin: str):
        """Split continuous Pinyin into syllables."""
        pass
