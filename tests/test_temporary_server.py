"""Actual chat handler combines verified sources without retaining temp notes."""
import io
import json
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from localmm_rag.server import make_handler

class TemporaryServerTests(unittest.TestCase):
    def handler(self, *, identity=True, service_error=None):
        self.owner = '11111111-1111-4111-8111-111111111111'
        self.conversation = '33333333-3333-4333-8333-333333333333'
        self.base = SimpleNamespace(chat=Mock(),book_profiles={'b@v': {'book_id':'b','version':'v'}})
        self.combined = SimpleNamespace(chat=Mock(return_value={'answer':'Combined answer','status':'partial','trace_id':'test'}),index=object())
        self.service = SimpleNamespace(create_context=Mock(return_value=('c'*32,None),side_effect=service_error),
            resolve_context=Mock(return_value=self.combined))
        self.notes = Mock()
        self.lock = threading.Lock()
        cls = make_handler(self.base,self.lock,SimpleNamespace(resolve=lambda value:value),
            book_runtime=SimpleNamespace(resolve=lambda _:self.base),notes_store=self.notes,
            temporary_api=SimpleNamespace(service=self.service))
        h = object.__new__(cls); h.path='/chat'; h.command='POST'
        body={'query':'Explain my uploaded lesson','allow_codex':False,'temporary_document_ids':['a'*32]}
        if identity:body['note_context']={'owner_id':self.owner,'conversation_id':self.conversation}
        data=json.dumps(body).encode();h.rfile=io.BytesIO(data)
        h.headers={'Content-Type':'application/json','Content-Length':str(len(data))}
        h.json_response=Mock();h.log_error=Mock()
        return h

    def test_system_owner_and_session_combine_current_document_with_selected_textbook(self):
        h=self.handler();h.do_POST()
        self.service.create_context.assert_called_once_with(self.owner,self.conversation,['a'*32],[{'book_id':'b','version':'v'}])
        self.combined.chat.assert_called_once();self.base.chat.assert_not_called()
        self.notes.capture.assert_not_called()
        self.assertEqual(h.json_response.call_args.args[1]['answer'],'Combined answer')
        self.assertFalse(self.lock.locked())

    def test_unready_or_foreign_document_never_falls_back_to_an_unrelated_answer(self):
        h=self.handler(service_error=ValueError('not ready'));h.do_POST()
        self.assertEqual(h.json_response.call_args.args[0],409)
        self.combined.chat.assert_not_called();self.base.chat.assert_not_called()
        self.assertFalse(self.lock.locked())

    def test_missing_trusted_identity_cannot_use_a_browser_selected_document(self):
        h=self.handler(identity=False);h.do_POST()
        self.service.create_context.assert_not_called();self.combined.chat.assert_not_called()
        self.assertEqual(h.json_response.call_args.args[0],409)

if __name__=='__main__':unittest.main()
