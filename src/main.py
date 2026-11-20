#!/usr/bin/python

from data_manager import Data
from pinyin_engine import PinyinEngine
import sources as sc


def main():

    data = Data()
    data.fill_dictionnaries(sc.pathes)

    pinyin_engine = PinyinEngine(data)

    #while True:

    print("\n -=- \n")


    pinyins_input = str(input(" > Write a word : "))

    pinyin_engine.suggestions_maker(pinyins_input)

    pinyin_engine.print_suggestions()

    print("\n -=- \n")

if __name__ == "__main__":

    main()
