
from operator import length_hint

from data_manager import Data
from data_manager import String

class PinyinEngine:

    def __init__(self, data: Data):
        self.data = data
        self.suggestions=[]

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

            for j in range(1,max_pinyin_size):

                if key in dc:
                    inc=len(key)
                    pinyin=key

                if i + j == size:
                    break

                key += text[i+j]

            sg_text.append(pinyin)
            i += inc
            #text[i]


    def search_word(self,input,sgt):
        """Return empty string if word not found"""

        dc = self.data.words_dc

        if input in dc :
            sgt.append(dc[input])


    def search_hanzi(self,input_seg,sgt):

        return


    def suggestions_maker(self,text) -> list[str]:

        String.type_checker(text)
        String.apply_format(text)

        sgt = []
        sg_text = []
        self.search_word(text,sgt)

        self.segmentor(text,sg_text)

        print(sg_text)

        self.search_hanzi(sg_text,sgt)

        return sgt


    def print(self, sgt):

        if not isinstance(sgt,list):
            return

        length = len(sgt)

        for i in range(length):
            print(f"\t#{i}. {sgt[i]}")
        return
