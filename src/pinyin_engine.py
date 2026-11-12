
class PinyinEngine:

    def __init__(self, dictionary):
        self.dc = dictionary

    def segment(self, text: str) -> list[str]:
        """Split continuous Pinyin into syllables."""

        word = ""
        pinyins=[]

        for c in text:

            word += str(c)

            if len(word) > 1 and word in self.dc:
                pinyins.append(word)
                word=""

        return pinyins

    def search(self, pinyins: list[str] = []):
        """Find Chinese characters matching Pinyin."""

        print(pinyins)

    def suggest(self, pinyin: str):
        """Return ranked Chinese candidate words."""
        pass
