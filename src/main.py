#!/usr/bin/python

from data_manager import Data
from pinyin_engine import PinyinEngine
import sys

source_path="data/luna_pinyin.txt"
words_dict_path="data/words.json"
characters_dict_path="data/characters.json"


def main():

    data = Data()
    data.fill_dictionnaries(source_path,characters_dict_path,words_dict_path)

    pinyin_engine = PinyinEngine(data.dc)

    #while True:

    print("\n -=- \n")

    pinyins_input = str(input(" > Write a word :"))

    #1 Segementation

    segments: list[str] = pinyin_engine.segment(pinyins_input)

    pinyin_engine.search(segments)

    print("\n -=- \n")

if __name__ == "__main__":

    main()
