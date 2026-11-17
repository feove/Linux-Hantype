
from data_manager import Data
from data_manager import String

class PinyinEngine:

    def __init__(self, data: Data):
        self.data = data
        self.suggestions=[]

    def is_in_dictionary(self,text: str):

        dc = self.data.characters_dc
        return text in dc

    def segmentor(self, text: str,sg_text: list[str]):
        """Split continuous Pinyin into syllables."""

        #sg_text contains all pinyin syllables
        length = len(text)

        if length < 2:
            return [text]

        is_segmented = False
        start=0

        limit=6

        tmp_txt = text[:2]
        #"".join(sg_text)
        for i in range(1,length):



            tmp_size = len(tmp_txt)

            if tmp_size > 1 and self.is_in_dictionary(tmp_txt):

                sg_text.append(tmp_txt)
                tmp_txt = ""
                start = i

                continue

            if i == length-1:
                i = start
            tmp_txt += text[i]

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
