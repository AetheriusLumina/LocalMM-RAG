"""Temporary routes use authenticated owner, bounded targets and source bytes."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from localmm_rag.temporary_http import TemporaryDocumentAPI

OWNER = '11111111-1111-4111-8111-111111111111'

class TemporaryHTTPTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.service = SimpleNamespace(
            worker=SimpleNamespace(ready_extensions=('pdf', 'docx', 'md')),
            upload=lambda *args: self.remember('upload', args),
            state=lambda *args: self.remember('state', args))
        self.api = TemporaryDocumentAPI(self.service)

    def remember(self, operation, args):
        self.calls.append((operation, args))
        return {'id': 'a' * 32, 'filename': 'lesson.md', 'stage': 'queued', 'source_scope': 'temporary_document'}

    def test_owner_required_before_body_or_registry_access(self):
        code, result = self.api.dispatch('POST', '/temporary-documents?filename=lesson.md', None, b'owned', 'application/octet-stream')
        self.assertEqual(code, 401)
        self.assertEqual(self.calls, [])

    def test_upload_uses_trusted_owner_and_only_plain_filename(self):
        code, result = self.api.dispatch('POST', '/temporary-documents?filename=lesson.md', OWNER, b'owned', 'application/octet-stream')
        self.assertEqual(code, 201)
        self.assertEqual(self.calls, [('upload', (OWNER, 'lesson.md', b'owned'))])
        self.assertIn('document', result)

    def test_status_does_not_take_owner_from_browser_query(self):
        path = '/temporary-documents/' + 'a' * 32
        self.assertEqual(self.api.dispatch('GET', path, OWNER)[0], 200)
        self.assertEqual(self.calls[-1], ('state', (OWNER, 'a' * 32)))
        self.assertEqual(self.api.dispatch('GET', path + '?owner=someone', OWNER)[0], 400)

    def test_invalid_route_or_nonbinary_upload_never_reaches_parser(self):
        for path, media in (('/temporary-documents?filename=../lesson.md', 'application/octet-stream'),
                            ('/temporary-documents?filename=lesson.md', 'application/json'),
                            ('/temporary-documents/' + 'a' * 32 + '/../../private', 'application/octet-stream')):
            self.assertEqual(self.api.dispatch('POST', path, OWNER, b'owned', media)[0], 400)
        self.assertEqual(self.calls, [])

if __name__ == '__main__': unittest.main()
