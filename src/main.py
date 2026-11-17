#!/usr/bin/python

from data_manager import Data
from pinyin_engine import PinyinEngine
import sources
import sys


def main():

    data = Data()
    data.fill_dictionnaries(sources.pathes)

    pinyin_engine = PinyinEngine(data)

    #while True:

    print("\n -=- \n")


    pinyins_input = str(input(" > Write a word : "))

    #1 search word
    suggestions = pinyin_engine.suggestions_maker(pinyins_input)

    # Segementation
    #segments: list[str] = pinyin_engine.segment(pinyins_input)


    print("\n -=- \n")

if __name__ == "__main__":

    main()
