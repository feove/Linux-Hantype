
from data_manager import Data
from data_manager import String

class PinyinEngine:

    def __init__(self, data: Data):
        self.data = data
        self.suggestions=[]

    def is_in_dictionary(self,text: str):

        dc = self.data.characters_dc
        return text in dc

    def segmentor(self, text: str) -> list[str]:
        """Split continuous Pinyin into syllables."""

        length = len(text)
        sg_text=[] #contain all pinyin syllables

        if length < 2:
            return [text]

        start=0
        i=0
        limit=6

        tmp_txt = text[i]

        while len("".join(sg_text)) != length:

            if self.is_in_dictionary(tmp_txt):


                sg_text.append(tmp_txt)
                start=i
                i += 1
                tmp_txt = text[i+1]

            else:

                print(sg_text)
                print('"',tmp_txt,'"',"is not in dictionary")
                print(i,start,tmp_txt)

                if i - start > limit:
                    i = start+1
                    tmp_txt = text[start:i]
                    if len(sg_text) != 0:
                        sg_text.pop()

                tmp_txt = text[:i]

                i += 1

            if i == 7:
                break
        return sg_text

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

        self.search_word(text,sgt)

        sg_text = self.segmentor(text)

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
