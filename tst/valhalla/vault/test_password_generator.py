import unittest

from src.valhalla.vault.password_generator import CHARACTER_SETS, LENGTH, generate_password


class TestGeneratePassword(unittest.TestCase):

    def test_uses_every_kind_of_character_and_never_repeats(self):
        passwords = [generate_password() for _ in range(500)]
        self.assertEqual(len(set(passwords)), 500)
        for password in passwords:
            self.assertEqual(len(password), LENGTH)
            for group in CHARACTER_SETS:
                self.assertTrue(set(password) & set(group))


if __name__ == "__main__":
    unittest.main()
