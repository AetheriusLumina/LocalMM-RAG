"""Server-to-server review protocol uses the canonical owner and no inference."""
import io
import json
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import test_note_reviews as fixtures
from localmm_rag import server


class ReviewHTTPTests(unittest.TestCase):
    def setUp(self):
        fixtures.NoteReviewTests.setUp(self)
        self.engine=SimpleNamespace(chat=Mock(side_effect=AssertionError('No inference permitted')),index=self.index)
        self.cls=server.make_handler(self.engine,threading.Lock(),object(),notes_store=self.store,notes_review_enabled=True)

    def handler(self,method,body=None,path=None):
        h=object.__new__(self.cls);h.path=path or '/learning-notes/'+self.identifier+'/reviews';h.command=method
        raw=json.dumps(body).encode() if body is not None else b''
        h.headers={'Content-Type':'application/json','Content-Length':str(len(raw))};h.rfile=io.BytesIO(raw)
        h.json_response=Mock();h.log_error=Mock();return h

    def body(self,**changes):
        result={'owner_id':self.owner,'action':'flag','comment':'Check this sign.','expected_revision':0,'request_id':'e'*32};result.update(changes);return result

    def test_review_post_then_get_returns_current_warning_with_original_record(self):
        h=self.handler('POST',self.body());h.do_POST();self.assertEqual(h.json_response.call_args.args[0],200)
        h=self.handler('GET',path='/learning-notes/'+self.identifier+'?owner='+self.owner);h.do_GET()
        result=h.json_response.call_args.args[1]
        self.assertEqual(result['review']['status'],'flagged');self.assertIn('UNVERIFIED OLD ANSWER',result['markdown'])
        self.engine.chat.assert_not_called()

    def test_wrong_owner_not_found_and_stale_revision_conflict(self):
        h=self.handler('POST',self.body(owner_id=self.other));h.do_POST();self.assertEqual(h.json_response.call_args.args[0],404)
        h=self.handler('POST',self.body());h.do_POST()
        h=self.handler('POST',self.body(request_id='f'*32));h.do_POST();self.assertEqual(h.json_response.call_args.args[0],409)

    def test_bad_json_duplicate_origin_and_oversize_fail_before_write(self):
        for changes in ({'extra':True},{'expected_revision':True},{'comment':'x'*2001}):
            h=self.handler('POST',self.body(**changes));h.do_POST();self.assertEqual(h.json_response.call_args.args[0],400)
        h=self.handler('POST',self.body());h.headers['Origin']='https://evil.invalid';h.do_POST();self.assertEqual(h.json_response.call_args.args[0],403)
        h=self.handler('POST',self.body());h.headers['Content-Length']='9000';h.do_POST();self.assertEqual(h.json_response.call_args.args[0],413)
        h=self.handler('POST');raw=b'{"owner_id":"x","owner_id":"y"}';h.headers['Content-Length']=str(len(raw));h.rfile=io.BytesIO(raw);h.do_POST()
        self.assertEqual(h.json_response.call_args.args[0],400)
        self.assertEqual(self.reviews.view(self.identifier,self.owner)['review']['revision'],0)

    def test_explicit_capability_required_and_legacy_download_unchanged(self):
        cls=server.make_handler(self.engine,threading.Lock(),object(),notes_store=self.store)
        h=self.handler('POST',self.body());h.__class__=cls;h.do_POST();self.assertEqual(h.json_response.call_args.args[0],404)
        h=self.handler('GET',path='/learning-notes/'+self.identifier+'?owner='+self.owner);h.__class__=cls;h.do_GET()
        self.assertNotIn('review',h.json_response.call_args.args[1])


if __name__=='__main__':unittest.main()
