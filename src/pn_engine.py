
import math
from operator import length_hint
from itertools import islice
from data_manager import Data
from data_manager import String


class PinyinEngine:

    MAX_SGT = 3
    def __init__(self, data: Data):
        max=PinyinEngine.MAX_SGT

        self.data = data
        self.segmentations=[]
        self.frequencies=[[] for _ in range(max)]
        self.suggestions=[[] for _ in range(max)]

    def top_score_bigrams(self, pinyin: str, hanzi: str) -> float:
         candidates = self.data.bigrams_dc.get(pinyin, {})
         frequency = candidates.get(hanzi, 0)

         return math.log1p(frequency)


    def add_pinyin(self,pinyin):
        self.segmentations.append(pinyin)

    def is_empty(self,pos:int):
        return len(self.suggestions[pos]) == 0

    def add_suggestion(self,hanzi,pos:int):
        self.suggestions[pos].append(hanzi)

    def add_frequency(self,freq,pos:int):
        self.frequencies[pos].append(round(math.log1p(freq),3))

    def pop_hanzi(self,id:int):
        if self.is_empty(id) == False:
            self.suggestions[id].pop()

    def add_hanzi(self,hanzi,id:int):
        self.suggestions[id].append(hanzi)

    def syllables_counter(self):
        return len(self.segmentations)


    def segmentor(self, text: str):
        """Split continuous Pinyin into syllables."""

        self.segmentations.clear()

        dc = self.data.characters_dc
        size=len(text)
        i=0
        max_pinyin_size=6
        pinyin=""

        while i < size:
            inc=1
            valid=False
            key=text[i]

            for j in range(1,max_pinyin_size + 1):
                if key in dc:
                    inc=len(key)
                    pinyin=key
                    valid=True

                if i + j == size:
                    break

                key += text[i+j]

            if valid:
                self.add_pinyin(pinyin)
            i += inc

    def search_word(self, text: str):
        dc = self.data.words_dc

        if text in dc:
            self.suggestions.extend(dc[text])
            return True

        return False

    def one_syllable(self):

        dc=self.data.characters_dc
        key=self.segmentations[0]

        if key in dc:
            values=dc[key]
            size = len(values)
            for id in range(self.MAX_SGT):
                if id < size:
                    self.add_suggestion(values[id],id)


    def two_syllables(self,text=None):

        dc=self.data.bigrams_dc
        seg=self.segmentations

        bigram="".join(seg) if text == None else text
        freq=[[] for _ in range(self.MAX_SGT)]

        if bigram in dc:
            keys = list(dc[bigram].keys())
            values = list(dc[bigram].values())
            size = len(keys)
            for id in range(self.MAX_SGT):
                if id < size:
                    self.add_suggestion(keys[id],id)
                    self.add_frequency(values[id],id)

        return freq

    def more_syllables(self):

        seg=self.segmentations
        size=len(seg)

        bigram = "".join(map(str, seg[:2]))
        del seg[:2]

        self.two_syllables(bigram)

        print(self.frequencies)


    def suggestor(self):

        count=self.syllables_counter()

        if count == 0:
            return

        match count:

            case 1:
                self.one_syllable()
            case 2:
                self.two_syllables()
            case _:
                self.more_syllables()

    def check(self,text):

        String.type_checker(text)
        text = String.apply_format(text)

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
            if len(sgs[i]) > 0:
                print(f"\t#{i+1}. {sgs[i]}")


        return

        """keys = list(dc_bigrams[key].keys())
        frequencies = list(dc_bigrams[key].values())

        for s in range(self.MAX_SGT):

            pos=s
            #print(f"text{s}",bigram)

            if frequencies[s] > last_frequencies[s]:
                self.pop_hanzi(pos)
                self.add_hanzi(sg[pn_1],pos)
                self.add_hanzi(sg[pn_2],pos)
            else:
                self.add_hanzi(sg[pn_2],pos)

            last_frequencies[s]=frequencies[s]"""
