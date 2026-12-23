"""User image observations and textbook evidence retain separate provenance."""
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from test_rescue_engine import fixture,answer

def asset():
    return {'id':'a'*32,'filename':'weather.png','sha256':'b'*64,'path':'private-original.png',
        'width':12,'height':9,'bytes':50,'media_type':'image/png','source_kind':'user_upload'}

class AttachmentEngineTests(unittest.TestCase):
    def test_plain_question_with_image_uses_codex_and_labels_user_source_without_pdf_page(self):
        engine,retrieval=fixture();engine.rescue_navigation=False
        received=[]
        def model(system,user,schema,assets,**kwargs):
            received.append((json.loads(user),assets,system));return answer(('E1','E2'))
        engine.fallback=SimpleNamespace(generate=model)
        record={'trace_id':'test','deadline':None,'attachments_input':[asset()]}
        with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_page_assets',return_value=[]):
            response=engine._chat('请解释',record)
        self.assertEqual(response['answered_by']['backend'],'codex')
        self.assertEqual(response['user_image_attachments'][0]['id'],'a'*32)
        self.assertEqual(response['sources'][0]['source_kind'],'user_upload')
        self.assertNotIn('pdf_pages',response['sources'][0])
        self.assertIn('/localmm/api/chat-attachments/'+'a'*32,response['answer'])
        self.assertNotIn('已附 PDF 原页图片',response['answer'])
        self.assertEqual(received[0][1][0]['path'],'private-original.png')
        self.assertEqual(received[0][0]['actual_user_image_attachments'][0]['evidence_ids'],['E2'])
        self.assertNotIn('path',received[0][0]['actual_user_image_attachments'][0])

    def test_disabled_online_never_calls_local_text_or_remote_to_read_image(self):
        engine,retrieval=fixture();engine.fallback=SimpleNamespace(generate=lambda *a,**k:self.fail('Online disabled'))
        engine.generator=SimpleNamespace(model='local',generate=lambda *a,**k:self.fail('Text model cannot read image'))
        record={'trace_id':'test','allow_codex':False,'attachments_input':[asset()]}
        with patch.object(engine,'retrieve',return_value=retrieval):response=engine._chat('请解释',record)
        self.assertEqual(response['status'],'insufficient');self.assertFalse(response['requires_network'])
        self.assertEqual(response['visual_status'],'not_read')

    def test_empty_library_keeps_current_user_image_and_makes_no_fake_book_search(self):
        engine,_=fixture();engine.library_only=True;engine.book_profiles={}
        engine.fallback=SimpleNamespace(generate=lambda *a,**k:answer(('E1',)))
        record={'trace_id':'test','attachments_input':[asset()]}
        with patch.object(engine,'retrieve',side_effect=AssertionError('No books to retrieve')):
            response=engine._chat('请解释',record)
        self.assertEqual(response['answered_by']['backend'],'codex')
        self.assertEqual(response['sources'][0]['source_kind'],'user_upload')
        self.assertIn('没有可检索的教材',response['answer'])
        self.assertEqual(record['images'],[])

    def test_current_image_reference_is_not_rejected_by_text_only_intent_resolution(self):
        engine,retrieval=fixture();engine.rescue_navigation=False
        received=[]
        def model(system,user,schema,assets,**kwargs):
            received.append(json.loads(user));return answer(('E1','E2'))
        engine.fallback=SimpleNamespace(generate=model)
        context={'messages':[],'omitted_messages':2}
        record={'trace_id':'test','attachments_input':[asset()],'conversation_input':context}
        with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_page_assets',return_value=[]),patch('localmm_rag.engine.resolve_question',side_effect=AssertionError('Text cannot resolve a visible attachment')):
            response=engine._chat('这张图说明什么？',record)
        self.assertEqual(response['answered_by']['backend'],'codex')
        self.assertEqual(received[0]['question'],'这张图说明什么？')
        self.assertEqual(received[0]['unverified_conversation_intent'],context)

if __name__=='__main__':unittest.main()
