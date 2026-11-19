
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

        start=0
        max_pinyin_size=6
        pinyin=""


        skip = 0
        #"".join(sg_text)
        #nihao
        for i in range(length):

            pny_found = False
            for j in range(1,max_pinyin_size):


                pinyin=""
                start=i
                key = text[start:j]
                print(f"Key = {key}")

                if self.is_in_dictionary(key):
                    pny_found = True
                    pinyin = key
                    skip = j

            if not pny_found:
                pinyin = "Pinyin not found"


            sg_text.append(pinyin)
            i += skip
           # print(text[i])
            #print(i)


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
