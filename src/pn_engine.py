
import math
from operator import length_hint
from itertools import islice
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

    def is_empty(self,pos:int):
        return len(self.suggestions[pos]) == 0

    def add_suggestion(self,hanzi,pos:int):

        self.suggestions[pos].append(hanzi)

    def pop_hanzi(self,pos:int):
        if self.is_empty(pos) == False:

            self.suggestions[pos].pop()

    def add_hanzi(self,hanzi,pos:int):
        self.suggestions[pos].append(hanzi)

    @staticmethod
    def slitor(text) -> list[str]:
        res = list(text)

        return res

    def syllables_counter(self):

        count=0
        for sy in self.segmentations:
            if sy != "invalid":
                count+=1

        return count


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


    def top_score_bigrams(self, pinyin: str, hanzi: str) -> float:
        candidates = self.data.bigrams_dc.get(pinyin, {})
        frequency = candidates.get(hanzi, 0)

        return math.log1p(frequency)


    def suggestor(self):
        dc_bigrams=self.data.bigrams_dc
        dc_characters=self.data.characters_dc
        sg = self.segmentations

        pn_1 = 0
        pn_2 = 1


        prev_freq=[0,0,0]


        while pn_2 < len(sg):

            if sg[pn_1] != "invalid" and sg[pn_2] != "invalid":

                key=sg[pn_1]+sg[pn_2]

                if key in dc_bigrams:


                    #print(key)
                    hanzis = list(dc_bigrams[key].keys())
                    freq = list(dc_bigrams[key].values())


                    split_hz = PinyinEngine.slitor(hanzis[0])
                    #print(f"Split [",split_hz,"]")


                    if freq[0] > prev_freq[0]:

 #                       print("BEFORE",split_hz)

                        self.pop_hanzi(0)
#                        print("AFTER",split_hz,"\n")

                    self.suggestions[0].extend(split_hz)
                    prev_freq[0] = freq[0]

                    #print("split list:",split_hanzis)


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

        """keys = list(dc_bigrams[key].keys())
        frequencies = list(dc_bigrams[key].values())

        for s in range(SUGGESTION_NUMBER):

            pos=s
            #print(f"text{s}",bigram)

            if frequencies[s] > last_frequencies[s]:
                self.pop_hanzi(pos)
                self.add_hanzi(sg[pn_1],pos)
                self.add_hanzi(sg[pn_2],pos)
            else:
                self.add_hanzi(sg[pn_2],pos)

            last_frequencies[s]=frequencies[s]"""
