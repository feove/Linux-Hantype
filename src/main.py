#!/usr/bin/python

from data_manager import Data
from pinyin_engine import PinyinEngine
import sys

source_path="data/luna_pinyin.txt"
dictionnary_path="data/pinyins.json"


def main():

    data = Data()
    data.fill_dictionnary(source_path,dictionnary_path)

    pinyin_engine = PinyinEngine(data.dc)

    while True:

        print("\n -=- \n")

        pinyins_input = input(" > Write a word :")



        print("\n -=- \n")

if __name__ == "__main__":

    main()
