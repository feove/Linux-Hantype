class MyClass:
    def public_method(self):
        """This is a public method — accessible anywhere."""
        print("Public method called")
        # You can call private methods from here
        self.__private_method()

    def _protected_method(self):
        """This is a protected method — intended for internal use."""
        print("Protected method called")

    def __private_method(self):
        """This is a private method — not directly accessible outside."""
        print("Private method called")


# Usage
obj = MyClass()

# Public method — accessible
obj.public_method()

# Protected method — accessible but discouraged
obj._protected_method()

# Private method — raises AttributeError if accessed directly
try:
    obj.__private_method()
except AttributeError as e:
    print("Error:", e)

# Accessing private method via name mangling (not recommended)
obj._MyClass__private_method()
