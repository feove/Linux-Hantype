from array import array
import json
from operator import le
import pprint
import hanzidentifier


class String:

    @staticmethod
    def is_string(s):
         return not isinstance(s,str)

    @staticmethod
    def contains_number(s):

        if String.is_string(s):
             raise TypeError("source_file must be a string")

        return any(ch.isdigit() for ch in s)


class Data:

    def __init__(self):
        self.dc = {}

    @staticmethod
    def is_valid_line(line) -> bool:

        if len(line) == 0:
            return False

        first_char=line[0]

        has_chinese = hanzidentifier.has_chinese(first_char)

        return has_chinese

    @staticmethod
    def splitor(s) -> list[str]:

        items = s.rstrip("\r\n").split("\t")

        if len(items) < 2:
            return []

        return [
            items[0],
            items[1].replace(" ", "")
        ]

    def add_item(self,key,value):
        if key in self.dc:

            self.dc[key].append(value)
        else:
            self.dc.setdefault(key,[value])

    def write_in_json(self,json_file):

        with open(json_file, "w", encoding="utf-8") as f:
            json.dump(self.dc, f, indent=2, ensure_ascii=False)

    def fill_dictionnary(self, source_file, json_file):


        pp = pprint.PrettyPrinter(indent=4, width=50)

        if String.is_string(source_file):
            raise TypeError("source_file must be a string")

        if  String.is_string(json_file):
            raise TypeError("json_file must be a string")

        try:

            with open(source_file, "r", encoding="utf-8") as src:

                for line in src:

                    if Data.is_valid_line(line) == False:
                        continue


                    items = Data.splitor(line)
                    value = items[0]  # Chinese Character

                    key = items[1] #One or more Pinyins

                    self.add_item(key,value)

                self.write_in_json(json_file)

            #pp.pprint(self.dc)
            #print(len(self.dc.keys()))
        except FileNotFoundError:
            print(f"Dictionary source file {source_file} not found")



    def build_json(self, file_path):

        if not isinstance(file_path, str):
            raise TypeError("file_path must be a string")

        try:
            with open(file_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                print(data)

        except FileNotFoundError:
            print(f"Dictionary file {file_path} not found")





'''
First idea to recognize chinese character

def is_chinese_character(line: str) -> bool:
     if not line:
         return False

     char = line[0]

     return (
         char == "\u3007"                         # 〇
         or "\u3100" <= char <= "\u312F"         # Zhuyin (Bopomofo)
         or "\u31A0" <= char <= "\u31BF"         # Extended Zhuyin
         or "\u3400" <= char <= "\u4DBF"         # CJK Extension A
         or "\u4E00" <= char <= "\u9FFF"         # Basic CJK
         or "\U00020000" <= char <= "\U0002A6DF"
         or "\U0002A700" <= char <= "\U0002B73F"
         or "\U0002B740" <= char <= "\U0002B81F"
         or "\U0002B820" <= char <= "\U0002CEAF"
         or "\U0002CEB0" <= char <= "\U0002EBEF"
         or "\U00030000" <= char <= "\U0003134F"
         or "\U00031350" <= char <= "\U000323AF"
'''
