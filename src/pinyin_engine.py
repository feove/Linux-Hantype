
from data_manager import Data
from data_manager import String

class PinyinEngine:

    def __init__(self, data: Data):
        self.data = data
        self.suggestions=[]

    def search_word(self,word):
        """Return empty string if word not found"""
        String.apply_format(word)

        dc = self.data.words_dc
        result=""

        if word in dc :
            result = dc[word]

        return result

    def suggestions_maker(self) -> list[str]:


        return



    def segment(self, text: str) -> list[str]:
        """Split continuous Pinyin into syllables."""
        return []



    def suggest(self, pinyin: list[str]):
        """Return ranked Chinese candidate words."""



        pass
