#!/usr/bin/python

from data_manager import Data
import sys

pinyin_source_path="data/luna_pinyin.txt"
pinyins_dictionnary_path="data/pinyins.json"


def main():

    data = Data()
    data.fill_dictionnary(pinyin_source_path,pinyins_dictionnary_path)

    #Data.pinyins_parser(dictionnary)
    #Data.build_json(pinyin_yaml_path)


if __name__ == "__main__":

    main()
