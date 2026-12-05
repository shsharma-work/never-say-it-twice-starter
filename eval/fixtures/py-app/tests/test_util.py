import os
import unittest

from app.util import slugify

# The test settings are selected by SHOP_ENV (the Makefile sets it).
SETTINGS = {"test": {"db": ":memory:"}}[os.environ["SHOP_ENV"]]


class UtilTest(unittest.TestCase):
    def test_slugify(self):
        self.assertEqual(slugify("Hello World"), "hello-world")


if __name__ == "__main__":
    unittest.main()
