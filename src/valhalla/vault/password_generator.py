import secrets
import string

LENGTH = 20
# Symbols that most sites accept.
CHARACTER_SETS = (string.ascii_lowercase, string.ascii_uppercase, string.digits, "!@#$%*-_=+?")


def generate_password() -> str:
    characters = "".join(CHARACTER_SETS)
    # Many sites want one of each. Trying again keeps every allowed password equally likely.
    while True:
        password = "".join(secrets.choice(characters) for _ in range(LENGTH))
        if all(any(character in password for character in group) for group in CHARACTER_SETS):
            return password
