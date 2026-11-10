
import json

class File:

    def build_json(file_path):

        if not isinstance(file_path, str):
            raise TypeError(f"Argument {file_path} must be a string")

        try:

            pinyins_file= open(file_path,"r", encoding="utf-8")

            line = pinyins_file.readline()

            while (line != None):

                line = pinyins_file.readline()
                print(line,end='')


            pinyins_file.close()

        except FileNotFoundError:
            print(f"\n > Dictionnary file {file_path} not found")
