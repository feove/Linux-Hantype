#!/usr/bin/python

from json_converter import File
import sys

pinyin_yaml_path="data/luna_pinyin.dict.yaml"
pinyin_json_path="data/pinyins.json"

def main():

    File.build_json(pinyin_json_path)

if __name__ == "__main__":

    main()
