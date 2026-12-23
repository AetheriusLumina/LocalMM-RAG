"""Optional notes API keeps legacy chat behavior and binds the explicit actor."""
import io
import json
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from localmm_rag import server


class NotesHTTP(unittest.TestCase):
    owner='11111111-1111-4111-8111-111111111111'
    conversation='33333333-3333-4333-8333-333333333333'
    def handler(self,method,path,body=None,**options):
        self.store=Mock();self.store.capture.return_value={'note_id':'a'*32,'state':'draft'}
        self.engine=SimpleNamespace(chat=Mock(return_value={'answer':'original [E1]','status':'answered'}),index=object())
        self.lock=threading.Lock()
        self.catalog=Mock()
        cls=server.make_handler(self.engine,self.lock,self.catalog,notes_store=self.store,**options)
        h=object.__new__(cls);h.path=path;h.command=method
        data=json.dumps(body or {}).encode()
        h.headers={'Content-Type':'application/json','Content-Length':str(len(data))};h.rfile=io.BytesIO(data)
        h.json_response=Mock();h.log_error=Mock();return h

    @patch.object(server,'NoteSearch')
    def test_personal_lookup_keeps_online_permission_out_of_private_recall(self,_search):
        import os
        for q in ('上回我记的复习笔记，能找回来吗？','上次我的思路错在哪？'):
            with self.subTest(q=q),patch.dict(os.environ,{'LOCALMM_STUDY_BOOKMARKS':'1'}):
                h=self.handler('POST','/chat',{'query':q,'allow_codex':True,
                    'note_context':{'owner_id':self.owner,'conversation_id':self.conversation}},
                    notes_recall_policy={'threshold':.65,'limit':3,'budget_seconds':1})
                self.engine.chat.return_value.update(_learning_only='recall',requires_network=False)
                h.do_POST()
                self.catalog.resolve.assert_not_called()
                self.assertIs(self.engine.chat.call_args.kwargs['allow_codex'],False)
                self.assertIsNone(self.engine.chat.call_args.kwargs['codex_choice'])
                self.store.capture.assert_not_called()

    @patch.object(server,'NoteSearch')
    def test_authorized_text_review_stays_available_for_non_navigation(self,_search):
        import os
        for q in ('请解释这两个数为什么不能相加。','帮我找回上次的学习卡，再对照这张图解释一下。'):
            with self.subTest(q=q),patch.dict(os.environ,{'LOCALMM_STUDY_BOOKMARKS':'1'}):
                h=self.handler('POST','/chat',{'query':q,'allow_codex':True,
                    'note_context':{'owner_id':self.owner,'conversation_id':self.conversation}},
                    notes_recall_policy={'threshold':.65,'limit':3,'budget_seconds':1})
                h.do_POST()
                self.catalog.resolve.assert_called_once()
                self.assertIs(self.engine.chat.call_args.kwargs['allow_codex'],True)

    def test_local_bookmark_after_scoped_review_rejects_untrusted_web_history(self):
        import os
        text='质数只有两个不同的正因数。'
        source=dict(id='E2',chunk_id='b::a',book_ref='b',book_id='b',version='v',
                    source_sha256='c',pdf_pages=[3,3])
        actor={'owner_id':self.owner,'conversation_id':self.conversation}
        first='质数是什么意思？'
        for scoped in (False,True):
            with self.subTest(scoped=scoped),patch.dict(os.environ,{'LOCALMM_STUDY_BOOKMARKS':'1'}):
                h=self.handler('POST','/chat',dict(query=first,allow_codex=True,note_context=actor))
                self.engine.book_profiles={'b':dict(source)}
                self.engine.index=SimpleNamespace(chunks={'b::a':dict(source,pdf_page_start=3,pdf_page_end=3,
                        text=text,semantic_text=text,heading_path=['目录','质数'])})
                self.engine.chat.return_value=dict(answer='模型初稿',status='partial',requires_network=True,
                    _scoped_text_review=scoped,trace_id='start',_pending_evidence_review=True)
                h.do_POST()
                self.assertNotIn('_scoped_text_review',h.json_response.call_args.args[1])
                self.store.capture.reset_mock()
                self.catalog.resolve.reset_mock()
                context=dict(omitted_messages=0,messages=[dict(role='user',content=first),
                                                           dict(role='assistant',content='用户改写过的回复')])
                body=dict(query='把刚才的重点整理成一张复习卡。',allow_codex=True,note_context=actor,
                          conversation=context)
                data=json.dumps(body).encode()
                h.rfile=io.BytesIO(data)
                h.headers['Content-Length']=str(len(data))
                self.engine.chat.return_value=dict(answer='未验证的回答',status='partial',requires_network=False,
                    sources=[source],trace_id='save',_learning_only='bookmark')
                h.do_POST()
                self.catalog.resolve.assert_not_called()
                self.assertFalse(self.engine.chat.call_args.kwargs['allow_codex'])
                if scoped:
                    self.store.capture.assert_called_once()
                    saved=self.store.capture.call_args.args[3]['answer']
                    self.assertIn(text,saved)
                    self.assertNotIn('改写过',saved)
                    self.assertNotIn('未验证的回答',saved)
                else:
                    self.store.capture.assert_not_called()

    def test_system_context_captures_after_chat_and_returns_draft_link(self):
        h=self.handler('POST','/chat',{'query':'question','allow_codex':False,
          'note_context':{'owner_id':self.owner,'conversation_id':self.conversation}})
        h.do_POST()
        self.assertEqual(self.store.capture.call_args.args[:3],(self.owner,self.conversation,'question'))
        response=h.json_response.call_args.args[1]
        self.assertIn('/localmm/api/learning-notes/'+'a'*32,response['answer'])
        self.assertFalse(self.lock.locked())

    def test_old_client_without_context_never_creates_or_borrows_owner(self):
        h=self.handler('POST','/chat',{'query':'question','allow_codex':False});h.do_POST()
        self.store.capture.assert_not_called()
        self.assertEqual(h.json_response.call_args.args[1]['answer'],'original [E1]')

    def test_study_body_is_kept_inside_note_capture(self):
        h = self.handler('POST', '/chat', {'query': 'question', 'allow_codex': False,
            'note_context': {'owner_id': self.owner, 'conversation_id': self.conversation}})
        self.engine.chat.return_value['_study_body'] = 'original [E1]'
        h.do_POST()
        self.assertEqual(self.store.capture.call_args.kwargs['study_body'], 'original [E1]')
        self.assertNotIn('_study_body', h.json_response.call_args.args[1])

    def test_pending_evidence_review_keeps_chat_without_saving_a_note(self):
        h = self.handler('POST', '/chat', {'query': 'question', 'allow_codex': False,
            'note_context': {'owner_id': self.owner, 'conversation_id': self.conversation}})
        self.engine.chat.return_value.update(status='partial', _pending_evidence_review=True)
        h.do_POST()
        response = h.json_response.call_args.args[1]
        self.store.capture.assert_not_called()
        self.assertEqual(response['learning_note']['status'], 'pending_evidence_review')
        self.assertIn('本轮未自动保存为复习笔记', response['answer'])
        self.assertNotIn('_pending_evidence_review', response)
        self.assertNotIn('/localmm/api/learning-notes/', response['answer'])

    def test_portable_chat_never_resolves_an_existing_private_codex_model(self):
        h = self.handler('POST', '/chat', {'query': 'question', 'allow_codex': True,
            'codex': {'model': 'gpt-6.1-sol', 'reasoning_effort': 'medium'}}, codex_enabled=False)
        h.do_POST()
        self.catalog.resolve.assert_not_called()
        self.assertIs(self.engine.chat.call_args.kwargs['allow_codex'], False)
        self.assertIsNone(self.engine.chat.call_args.kwargs['codex_choice'])

    def test_temporary_image_description_in_a_text_followup_cannot_become_personal_note(self):
        context={'messages':[{'role':'user','content':'Explain my temporary private picture'},
           {'role':'assistant','content':'The temporary image has a distinctive private feature.'}],'omitted_messages':0}
        h=self.handler('POST','/chat',{'query':'What explains that feature?','allow_codex':False,
          'conversation':context,'note_context':{'owner_id':self.owner,'conversation_id':self.conversation}})
        h.do_POST();self.store.capture.assert_not_called()
        self.assertEqual(h.json_response.call_args.args[1]['answer'],'original [E1]')

    def test_explicit_request_reports_when_a_cross_session_note_is_not_saved(self):
        for query in ('帮我整理成一张复习卡。','给我留一张对照笔记。','请把这段记成学习笔记。'):
            h=self.handler('POST','/chat',{'query':query,'allow_codex':False,
              'conversation':{'messages':[],'omitted_messages':2},
              'note_context':{'owner_id':self.owner,'conversation_id':self.conversation}})
            h.do_POST()
            self.store.capture.assert_not_called()
            response=h.json_response.call_args.args[1]
            self.assertIn('本轮未保存到笔记库',response['answer'])
            self.assertTrue(response['answer'].endswith('original [E1]'))
            self.assertEqual(response['learning_note']['status'],'not_eligible_untrusted_history')

    def test_reading_notes_or_declining_storage_is_not_a_write_request(self):
        for query in ('上次记的笔记说了什么？','不要帮我保存笔记。','笔记里这行是什么意思？'):
            h=self.handler('POST','/chat',{'query':query,'allow_codex':False,
              'conversation':{'messages':[],'omitted_messages':2},
              'note_context':{'owner_id':self.owner,'conversation_id':self.conversation}})
            h.do_POST()
            self.store.capture.assert_not_called()
            self.assertEqual(h.json_response.call_args.args[1]['answer'],'original [E1]')

    def test_find_a_personal_note_is_not_a_textbook_search(self):
        from localmm_rag.learning import lookup_note
        self.assertTrue(lookup_note('上次我留的复习卡还能找到吗？'))
        self.assertTrue(lookup_note('我前几天保存了一张对照笔记，帮我找一下。'))
        self.assertFalse(lookup_note('帮我找这次上传的笔记里提到的例题。'))
        self.assertFalse(lookup_note('我昨天写好了学习卡，书里这一章怎么理解？'))

    def test_omitted_history_also_lacks_trusted_retention_provenance(self):
        h=self.handler('POST','/chat',{'query':'that earlier picture','allow_codex':False,
          'conversation':{'messages':[],'omitted_messages':2},
          'note_context':{'owner_id':self.owner,'conversation_id':self.conversation}})
        h.do_POST();self.store.capture.assert_not_called()

    def test_note_disk_failure_preserves_answer_and_annotates_failure(self):
        h=self.handler('POST','/chat',{'query':'question','allow_codex':False,
          'note_context':{'owner_id':self.owner,'conversation_id':self.conversation}})
        self.store.capture.side_effect=OSError('disk full');h.do_POST()
        self.assertEqual(h.json_response.call_args.args[1]['answer'],'original [E1]')
        self.assertEqual(h.json_response.call_args.args[1]['learning_note']['status'],'unavailable')

    def test_even_failed_error_audit_cannot_discard_the_delivered_answer(self):
        h=self.handler('POST','/chat',{'query':'question','allow_codex':False,
          'note_context':{'owner_id':self.owner,'conversation_id':self.conversation}})
        import os
        root=Path(__file__).resolve().parents[1]
        default=root/'.test-artifacts/notes-http'
        self.engine.work_root=Path(os.environ.get('LOCALMM_BOOK_TEST_ARTIFACTS',default))
        self.store.capture.side_effect=OSError('disk full')
        with patch('localmm_rag.server.write_json',side_effect=OSError('disk full')):h.do_POST()
        self.assertEqual(h.json_response.call_args.args[1]['answer'],'original [E1]')

    def test_owner_is_required_for_read_and_passed_without_path_interpolation(self):
        h=self.handler('GET','/learning-notes/'+'a'*32+'?owner='+self.owner)
        self.store.get.return_value={'owner_id':self.owner,'note_id':'a'*32,'markdown':'draft'};h.do_GET()
        self.store.get.assert_called_once_with('a'*32,self.owner)
        h=self.handler('GET','/learning-notes/'+'a'*32);h.do_GET()
        self.assertEqual(h.json_response.call_args.args[0],400)

    def test_invalid_system_identity_fails_before_inference(self):
        h=self.handler('POST','/chat',{'query':'question','allow_codex':False,
          'note_context':{'owner_id':'../other','conversation_id':self.conversation}});h.do_POST()
        self.engine.chat.assert_not_called();self.assertEqual(h.json_response.call_args.args[0],400)


from localmm_rag.learning import lookup_note


class ExplicitRecallTests(unittest.TestCase):
    def test_personal_navigation_can_mention_a_visual_subject(self):
        for q in ('上周在电路图里标注的备忘，能帮我调出来吗？','上次我画的曲线图有问题，能不能找回给我留的提醒？',
                  '上回做练习我哪里错了，还能打开那次的学习记录吗？','我前几天存的复习卡在哪儿？'):
            with self.subTest(q=q):
                self.assertTrue(lookup_note(q))

    def test_no_unrelated_or_untrusted_scope(self):
        for q in ('上次我把笔记发给老师，请帮我找附件里的示意图。','帮我找出今天实验里的记录。',
                  '我上周在笔记里看到一道题，帮我找书里的原图。','昨天整理的值班记录在哪儿？',
                  '别找我上次的复习卡，给我讲课。','把上次的笔记给我同学打开。',
                  '上次写过笔记，帮我找到图上最小的数。','我想打开别人的复习卡。'):
            with self.subTest(q=q): self.assertFalse(lookup_note(q))

    def test_multi_intent_preserves_the_actual_reading_request(self):
        for q in ('帮我打开上次的学习卡，再对照这张图解释一下。','找回上次的复习卡，再给我出一道练习。'):
            self.assertFalse(lookup_note(q))


if __name__=='__main__':unittest.main()
