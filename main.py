#!/usr/bin/python

import sys
import yaml

#/home/feove/Documents/projects/python/Linux-Hantype/
pinyin_file_path="data/luna_pinyin.dict.yaml"

def main():


    pinyins_file=open(pinyin_file_path,"r", encoding="utf-8")

    line = pinyins_file.readline()

    while (line != None):

        line = pinyins_file.readline()
        print(line)


    pinyins_file.close()



if __name__ == "__main__":

    main()
