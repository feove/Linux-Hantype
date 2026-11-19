
from operator import length_hint

from data_manager import Data
from data_manager import String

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

            if pinyin != "invalid" or not self.is_last_pinyin_invalid(sg_text):
                sg_text.append(pinyin)

            i += inc

    def search_word(self, text: str, sgt: list[str]):
        dc = self.data.words_dc

        if text in dc:
            sgt.extend(dc[text])


    def search_hanzi(self,input_seg,sgt):

        return


    def suggestions_maker(self,text) -> list[str]:

        String.type_checker(text)
        text = String.apply_format(text)

        sgt = []
        sg_text = []

        word_found = self.search_word(text,sgt)
        if not word_found:
            self.segmentor(text,sg_text)
            self.search_hanzi(sg_text,sgt)

        return sgt


    def print(self, sgt):

        if not isinstance(sgt,list):
            return

        length = len(sgt)

        for i in range(length):
            print(f"\t#{i}. {sgt[i]}")
        return
