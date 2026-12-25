"""
The bytes of a report and the words that are written with a number: the same content gives the same bytes, with sorted keys, no spaces and only ASCII, and
a plural is written the way it is given. MIT licence.
"""
import hashlib
import json
import unittest

from revision_diff import report as rep
from revision_diff import rules


class Canonical(unittest.TestCase):
    def test_the_keys_are_sorted_and_there_is_no_space_and_nothing_but_ascii(self):
        self.assertEqual(rep.canonical({'b': [1, 2, {'y': None, 'x': True}], 'a': 'x y'}), b'{"a":"x y","b":[1,2,{"x":true,"y":null}]}')
        self.assertEqual(rep.canonical({'n': 'caf\u00e9 \u20ac'}), b'{"n":"caf\\u00e9 \\u20ac"}')

    def test_the_same_content_in_another_order_of_the_keys_gives_the_same_bytes(self):
        self.assertEqual(rep.canonical({'a': 1, 'b': 2, 'c': {'d': 3, 'e': 4}}), rep.canonical({'c': {'e': 4, 'd': 3}, 'b': 2, 'a': 1}))

    def test_the_hash_of_the_rules_is_the_hash_of_their_bytes(self):
        text = rep.canonical(rep.rules_description())
        self.assertEqual(rep.rules_sha256(), hashlib.sha256(text).hexdigest())
        self.assertEqual(json.loads(text)['facts_version'], rules.FACTS_VERSION)
        self.assertEqual(rep.sha256_hex(b'abc'), 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad')


class Words(unittest.TestCase):
    def test_a_number_and_its_word(self):
        self.assertEqual([rep.count(n, 'file') for n in (0, 1, 2)], ['0 files', '1 file', '2 files'])
        self.assertEqual([rep.count(n, 'class', 'classes') for n in (0, 1, 2)], ['0 classes', '1 class', '2 classes'])

    def test_the_order_of_a_list_is_the_order_of_the_utf_8_bytes_and_a_name_that_is_not_text_keeps_its_bytes(self):
        names = ['b', 'B', 'a', '\u00e9', 'z', 'caf\u00e9']
        self.assertEqual(sorted(names, key=rep.key), ['B', 'a', 'b', 'caf\u00e9', 'z', '\u00e9'])
        self.assertEqual(rep.key('\udcff'), b'\xff')


if __name__ == '__main__':
    unittest.main()
