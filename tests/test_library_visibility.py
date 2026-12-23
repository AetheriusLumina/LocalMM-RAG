"""Only explicitly identified engineering uploads are hidden, never titles."""
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
import unittest
import uuid

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / 'src'))
from localmm_rag.library_visibility import visible_library_records
ARTIFACTS=Path(os.environ.get('LOCALMM_TEMP_TEST_ARTIFACTS',str(BACKEND/'.test-artifacts/temporary-documents')))

class LibraryVisibilityTests(unittest.TestCase):
    def test_exact_upload_policy_hides_all_attempts_without_changing_records(self):
        root = ARTIFACTS / ('visibility_' + uuid.uuid4().hex)
        root.mkdir(parents=True)
        (root / 'user-hidden-uploads.json').write_text(json.dumps({'schema_version': 'localmm-rag.ui-hidden.v1',
            'hidden_upload_ids': ['a' * 32]}), encoding='utf-8')
        books = [{'upload_id': 'a' * 32, 'default_search_enabled': False, 'title': 'Owned fixture'},
                 {'upload_id': 'b' * 32, 'default_search_enabled': False, 'title': 'Fictional is a legitimate learner title'}]
        tasks = [{'upload_id': 'a' * 32, 'stage': 'failed'}, {'upload_id': 'a' * 32, 'stage': 'ready'},
                 {'upload_id': 'b' * 32, 'stage': 'failed'}]
        before = deepcopy((books, tasks))
        a, b = visible_library_records(root, books, tasks)
        self.assertEqual(a, books[1:]); self.assertEqual(b, tasks[2:])
        self.assertEqual((books, tasks), before)

    def test_absent_policy_keeps_a_normally_excluded_book_visible(self):
        root = ARTIFACTS / ('visibility_' + uuid.uuid4().hex)
        root.mkdir(parents=True)
        book = {'upload_id': 'a' * 32, 'default_search_enabled': False}
        self.assertEqual(visible_library_records(root, [book], []), ([book], []))

    def test_hidden_active_source_must_not_silently_remain_in_default_retrieval(self):
        root = ARTIFACTS / ('visibility_' + uuid.uuid4().hex)
        root.mkdir(parents=True)
        (root / 'user-hidden-uploads.json').write_text(json.dumps({'schema_version': 'localmm-rag.ui-hidden.v1',
            'hidden_upload_ids': ['a' * 32]}), encoding='utf-8')
        with self.assertRaises(ValueError):
            visible_library_records(root, [{'upload_id': 'a' * 32, 'default_search_enabled': True}], [])

if __name__ == '__main__': unittest.main()
