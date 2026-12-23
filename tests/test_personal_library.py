"""Local, anonymous fixtures only. No models, accounts or credentials required."""
import hashlib
import json
from pathlib import Path
import secrets
import sys
import tempfile
import unittest
import uuid
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from localmm_rag.operator_access import OperatorAccess
from localmm_rag.library_removal import remove_version, cleanup_removed
from localmm_rag.library_store import LibraryStore


class PersonalLibraryTests(unittest.TestCase):
    def setUp(self):
        self.actor = str(uuid.uuid4())
        self.key = secrets.token_hex(32)
        self.access = OperatorAccess(self.actor, self.key)
        self.token = dict(request_id=uuid.uuid4().hex, cancel_token=secrets.token_hex(32))

    def test_both_server_and_user_required(self):
        request = {'X-LocalMM-Actor': self.actor, 'X-LocalMM-Service': self.key}
        self.assertTrue(self.access.allows(request))
        self.assertFalse(self.access.allows({**request,'X-LocalMM-Actor':str(uuid.uuid4())}))
        self.assertFalse(self.access.allows({'X-LocalMM-Actor':self.actor}))
        self.assertFalse(self.access.allows({}))

    def test_only_one_registered_turn_and_only_same_user(self):
        owner = {'owner_id':self.actor}
        self.assertFalse(self.access.consume(owner,self.token))
        self.access.admit(self.token)
        self.assertFalse(self.access.consume({'owner_id':str(uuid.uuid4())},self.token))
        self.assertFalse(self.access.consume(owner,{**self.token,'cancel_token':secrets.token_hex(32)}))
        self.assertTrue(self.access.consume(owner,self.token))
        self.assertFalse(self.access.consume(owner,self.token))

    def test_expired_grant(self):
        with patch('localmm_rag.operator_access.time.monotonic',return_value=0):
            self.access.admit(self.token)
        with patch('localmm_rag.operator_access.time.monotonic',return_value=121):
            self.assertFalse(self.access.consume({'owner_id':self.actor},self.token))

    def test_cleanup_cannot_remove_an_existing_upload(self):
        with tempfile.TemporaryDirectory() as path:
            store = LibraryStore(Path(path))
            original = store.save_upload('example.md', b'unit')
            cleanup_removed(store)
            with store._db(write=True) as db:
                db.execute("INSERT INTO removal_queue VALUES ('uploads',?)",(original['upload_id'],))
            self.assertEqual(cleanup_removed(store),1)
            self.assertEqual(store.read_source(original['upload_id']),b'unit')

    def test_unknown_version_never_removes_a_file(self):
        with tempfile.TemporaryDirectory() as path:
            store = LibraryStore(Path(path))
            f = store.save_upload('note.md', b'just an example')
            with self.assertRaises(KeyError):
                remove_version(store,dict(book_id='sample', version='old', source_sha256=f['sha256']))
            self.assertTrue(Path(f['source_path']).is_file())
