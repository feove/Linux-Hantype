
from operator import length_hint

from data_manager import Data
from data_manager import String

SUGGESTION_NUMBER=3

class PinyinEngine:


    def __init__(self, data: Data):
        self.data = data

        self.segmentations=[]
        self.suggestions=[[] for _ in range(SUGGESTION_NUMBER)]

    @staticmethod
    def last_invalid(sg_text: list[str]) -> bool:

        if sg_text == []:
            return False
        size = len(sg_text)

        return sg_text[size - 1] == "invalid"

    def add_pinyin(self,pinyin):

        sgt = self.segmentations

        last_invalid = self.last_invalid(sgt)

        if pinyin != "invalid" or not last_invalid :
            self.segmentations.append(pinyin)

    def add_suggestion(self,hanzi,pos:int):

        self.suggestions[pos].append(hanzi)

    def segmentor(self, text: str):
        """Split continuous Pinyin into syllables."""

        self.segmentations.clear()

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


            self.add_pinyin(pinyin)

            i += inc

    def search_word(self, text: str):
        dc = self.data.words_dc

        if text in dc:
            self.suggestions.extend(dc[text])
            return True

        return False


    def top_score_bigrams(self,hanzi1, hanzi2):

        word = hanzi1+hanzi2

        dc = self.data.bigrams_dc

        pass

    def suggestor(self):
        dc = self.data.bigrams_dc


        sg=self.segmentations
        size=len(sg)

        pn_1=0
        pn_2=1

        while pn_2 < size:

            if sg[pn_1] != "invalid" and sg[pn_2] != "invalid":
                bigram=sg[pn_1]+sg[pn_2]

                if bigram in dc:

                    keys = list(dc[bigram].keys())

                    for s in range(SUGGESTION_NUMBER):
                        text=keys[s]
                        self.add_suggestion(text,s)

            pn_1 += 1
            pn_2 += 1

    def check(self,text):

        String.type_checker(text)
        text = String.apply_format(text)

        word_found = self.search_word(text)

        if not word_found:

            self.segmentor(text)
            self.suggestor()


    def print_segmentation(self):

        sgt = self.segmentations

        length = len(sgt)
        print("\n > Segmentation: [ ",end="")

        for i in range(length):
            end = "" if i == length-1 else ", "

            print(f"\"{sgt[i]}\"",end=end)
        print(" ]\n")


    def print_suggestions(self):
        sgs = self.suggestions

        if not isinstance(sgs,list):
            return

        length = len(sgs)
        print("\n > Suggestions: \n")

        for i in range(length):
            print(f"\t#{i+1}. {sgs[i]}")


        return
