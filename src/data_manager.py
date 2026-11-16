from array import array
import json
from operator import le
import pprint
import hanzidentifier


class String:

    @staticmethod
    def type_checker(string):

        if not isinstance(string,str):
            raise TypeError(f"{string} must be a string")

    @staticmethod
    def apply_format(s):
        String.type_checker(s)

        s.lower()
        s.replace(" ", "")

        return s

class Data:

    def __init__(self):
        self.characters_dc = {}
        self.words_dc = {}



    def fill_characters_dc(self,characters_src):

        try:

            with open(characters_src) as src:

                self.characters_dc = json.load(src)

        except FileNotFoundError:
            print(f"Dictionary source file {characters_src} not found")


    def fill_words_dc(self,words_src):

        try:

            with open(words_src) as src:

                self.words_dc = json.load(src)

        except FileNotFoundError:
            print(f"Dictionary source file {words_src} not found")


    def fill_dictionnaries(self, sources):

        characters_src = sources["characters"]
        words_src = sources["words"]

        String.type_checker(characters_src)
        String.type_checker(words_src)

        self.fill_words_dc(characters_src)
        self.fill_characters_dc(words_src)
