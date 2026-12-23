import unittest
from localmm_rag.library_selection import parse_book_selections


class SelectionTests(unittest.TestCase):
    def test_empty_is_explicit_legacy_scope(self):
        self.assertEqual(parse_book_selections(None), [])
        self.assertEqual(parse_book_selections([]), [])

    def test_book_and_version_both_required_and_preserved(self):
        value = [{'book_id': 'book_123', 'version': 'v_1'}]
        self.assertEqual(parse_book_selections(value), value)

    def test_paths_extra_fields_duplicate_versions_and_wrong_types_rejected(self):
        cases = [[{'book_id': '../private', 'version': '1'}], [{'book_id': 'CON', 'version': '1'}],
            [{'book_id': 'book', 'version': 'v1', 'source_path': 'C:/private'}],
            [{'book_id': 'book', 'version': 'v1'}]*2, ['book'], {'book_id': 'book'}, '[]']
        for value in cases:
            with self.subTest(value=value), self.assertRaises(ValueError): parse_book_selections(value)


if __name__ == '__main__': unittest.main()
