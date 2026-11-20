
from operator import length_hint

from data_manager import Data
from data_manager import String

SUGGESTION_NUMBER=3

class PinyinEngine:


    def __init__(self, data: Data):
        self.data = data
        self.suggestions=[]

    @staticmethod
    def is_last_pinyin_invalid(sg_text: list[str]) -> bool:

        if sg_text == []:
            return False
        size = len(sg_text)

        return sg_text[size - 1] == "invalid"

    def segmentor(self, text: str,sg_text: list[str]):
        """Split continuous Pinyin into syllables."""

        dc = self.data.characters_dc
        size=len(text)
        i=0
        max_pinyin_size=6

        while i < size:
            inc=1
            pinyin="invalid"
            key=text[i]

            for j in range(1,max_pinyin_size + 1):

                if key in dc:
                    inc=len(key)
                    pinyin=key

                if i + j == size:
                    break

                key += text[i+j]

            last_invalid = self.is_last_pinyin_invalid(sg_text)
            if pinyin != "invalid" or not last_invalid :
                sg_text.append(pinyin)

            i += inc

    def search_word(self, text: str):
        dc = self.data.words_dc

        if text in dc:
            self.suggestions.extend(dc[text])
            return True

        return False

    def search_hanzi(self,sg_text: list[str]):

        dc = self.data.characters_dc
        i_pny = 0

        for i_s in range(SUGGESTION_NUMBER):

            for pinyin in sg_text:

                size = len(dc[pinyin])

                if i_s == size:
                    continue

                self.suggestions.extend(dc[pinyin][i_pny])
                i_pny += 1

    def suggestions_maker(self,text):

        String.type_checker(text)
        text = String.apply_format(text)

        word_found = self.search_word(text)

        if not word_found:
            sg_text = []
            self.segmentor(text,sg_text)
            self.search_hanzi(sg_text)

    def print_suggestions(self):
        sgt = self.suggestions

        if not isinstance(sgt,list):
            return

        length = len(sgt)
        print("\n suggestions \n")

        for i in range(length):
            print(f"\t#{i}. {sgt[i]}")

        print(" -- ")
        return
