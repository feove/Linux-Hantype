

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


First idea to find out wether a line can be used for the json dictionary
@staticmethod
def is_valid_line(line) -> bool:

    if len(line) == 0:
        return False

    first_char=line[0]

    has_chinese = hanzidentifier.has_chinese(first_char)

    return has_chinese

'''
