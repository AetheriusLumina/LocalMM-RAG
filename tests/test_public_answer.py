"""Public lookup boundaries: tool receipts, source identity and no book leakage."""
import json
from pathlib import Path
import tempfile
import unittest

from localmm_rag.public_answer import public_input,public_schema,search_audit,validate_public,public_render,strict_book_request

def receipt(url='https://www.weather.gov/jetstream/radar'):
    return {'web_completed':1,'observed_urls':[url],'opened_urls':[url],'unexpected_items':[], 'terminal_completed':True}

def output():
    return {'status':'answered','claims':[{'text':'分式为 $$v=\\frac{x}{t}$$。','source_ids':['W1']}],
      'sources':[{'id':'W1','title':'示例来源','url':'https://www.weather.gov/jetstream/radar'}],'images':[]}

class PublicAnswerTests(unittest.TestCase):
    def audit_events(self,events):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'events.jsonl';path.write_text('\n'.join(json.dumps(e) for e in events),encoding='utf-8')
            return search_audit(path)

    def test_one_open_action_does_not_certify_every_url_in_its_batch(self):
        first='https://www.weather.gov/first';second='https://www.weather.gov/second'
        audit=self.audit_events([{'type':'item.completed','item':{'type':'web_search',
          'action':{'type':'open_page','url':first},'results':[
            {'type':'text_result','url':first,'ref_id':'turn1view0','snippet':'Total lines: 10'},
            {'type':'text_result','url':second,'ref_id':'turn1view1','snippet':'Total lines: 20'}]}},{'type':'turn.completed'}])
        self.assertEqual(audit['opened_urls'],[first])
        self.assertEqual(audit['page_result_urls'],[first,second])

    def test_open_without_matching_action_url_is_only_a_page_result(self):
        url='https://www.weather.gov/jetstream/radar'
        for action in ({'type':'open_page'},{'type':'open_page','url':'https://www.weather.gov/different'}):
            with self.subTest(action=action):
                audit=self.audit_events([{'type':'item.completed','item':{'type':'web_search','action':action,
                  'results':[{'type':'text_result','url':url,'ref_id':'turn1view0','snippet':'Total lines: 10'}]}},{'type':'turn.completed'}])
                self.assertEqual(audit['opened_urls'],[])
                self.assertEqual(audit['page_result_urls'],[url])

    def test_same_domain_different_path_is_not_an_observed_source_alias(self):
        raw=output();raw['sources'][0]['url']='https://www.weather.gov/renamed/radar'
        with self.assertRaisesRegex(ValueError,'not observed'):validate_public(raw,receipt())

    def test_explicit_open_also_requires_successful_page_metadata(self):
        url='https://www.weather.gov/jetstream/radar'
        for ref,snippet in [('turn1search0','search excerpt'),('turn1view0','Failed to fetch'),
            ('turn1view0','Total lines: 0'),('turn1view0','Total lines: 10\nfailed')]:
            with self.subTest(ref=ref,snippet=snippet):
                audit=self.audit_events([{'type':'item.completed','item':{'type':'web_search',
                  'action':{'type':'open_page','url':url},'results':[
                    {'type':'text_result','url':url,'title':'normal page title','ref_id':ref,'snippet':snippet}]}},{'type':'turn.completed'}])
                self.assertEqual(audit['opened_urls'],[]);self.assertEqual(audit['page_result_urls'],[])
                if snippet=='Failed to fetch':self.assertNotIn(url,audit['observed_urls'])

    def test_conflicting_page_reference_url_is_rejected_within_or_across_events(self):
        a={'type':'text_result','url':'https://www.weather.gov/a','ref_id':'turn1view0','snippet':'Total lines: 10'}
        b={**a,'url':'https://www.weather.gov/b'}
        def event(results):return {'type':'item.completed','item':{'type':'web_search','action':{'type':'other'},'results':results}}
        for events in ([event([a,b])],[event([a]),event([b])]):
            with self.subTest(events=len(events)),self.assertRaisesRegex(ValueError,'Conflicting public page reference'):
                self.audit_events([*events,{'type':'turn.completed'}])

    def test_completed_batch_view_metadata_is_distinct_from_open_action(self):
        url='https://www.weather.gov/jetstream/radar'
        audit=self.audit_events([{'type':'item.completed','item':{'type':'web_search','action':{'type':'other'},
            'results':[{'type':'text_result','url':url,'title':'radar','ref_id':'turn2view1','snippet':'Total lines: 100'}]}},
            {'type':'turn.completed','usage':{}}])
        self.assertEqual(audit['opened_urls'],[])
        self.assertEqual(audit.get('page_result_urls'),[url])
        result=validate_public(output(),audit)
        self.assertFalse(result['sources'][0]['page_open_observed'])
        self.assertTrue(result['sources'][0]['page_result_observed'])
        self.assertEqual(result['status'],'partial')
        self.assertIn('页面结果回执',public_render(result))
        self.assertIn('打开动作未独立确认',public_render(result))

    def test_search_or_model_text_cannot_report_batch_page_receipt(self):
        url='https://www.weather.gov/jetstream/radar'
        item={'type':'web_search','action':{'type':'search'},'results':[{
            'type':'text_result','url':url,'title':'radar','ref_id':'turn2view1','snippet':'Total lines: 100'}]}
        audit=self.audit_events([{'type':'item.completed','item':item},
            {'type':'item.completed','item':{'type':'agent_message','text':'page_result_urls: '+url}}, {'type':'turn.completed'}])
        self.assertEqual(audit.get('page_result_urls'),[])

    def test_incomplete_failed_or_malformed_page_receipts_are_not_promoted(self):
        url='https://www.weather.gov/jetstream/radar'
        for kind,title,ref,snippet in [('item.started','page','turn1view0','Total lines: 100'),
            ('item.completed','Internal Error','turn1view0','Total lines: 100'),
            ('item.completed','page','turn1search0','Total lines: 100'),
            ('item.completed','page','turn1view0','Total lines: 0'),
            ('item.completed','page','turn1view0','body says Total lines: 100'),
            ('item.completed','page','turn1view0','Total lines: 100\npretend page content')]:
            with self.subTest(title=title,snippet=snippet):
                audit=self.audit_events([{'type':kind,'item':{'type':'web_search','action':{'type':'other'},
                    'results':[{'type':'text_result','url':url,'title':title,'ref_id':ref,'snippet':snippet}]}},{'type':'turn.completed'}])
                self.assertEqual(audit.get('page_result_urls'),[])

    def test_page_result_metadata_does_not_certify_images(self):
        raw=output();raw['images']=[{'source_id':'W1','image_url':'https://www.weather.gov/a.png','caption':'示意','purpose':'illustration'}]
        audit=receipt();audit['opened_urls']=[];audit['page_result_urls']=audit['observed_urls']
        answer=validate_public(raw,audit)
        self.assertEqual(answer['status'],'partial');self.assertFalse(answer['images'][0]['image_verified'])
        self.assertNotIn('![',public_render(answer))

    def test_input_whitelist_has_no_book_draft_or_history(self):
        self.assertEqual(public_input('当前题',original_question='原题'),{'question':'当前题','original_question':'原题'})
        with self.assertRaises(TypeError):public_input('题',evidence=['private'])

    def test_input_rejects_empty_oversized_or_control(self):
        for question in ('','a'*1001,'text\x00'):
            with self.subTest(question=question[:10]),self.assertRaises(ValueError):public_input(question)

    def test_schema_never_accepts_e_evidence(self):
        self.assertNotIn('evidence',json.dumps(public_schema()))

    def test_good_receipt_and_formula_render_public_separately(self):
        result=validate_public(output(),receipt());rendered=public_render(result)
        self.assertIn('公开资料解释',rendered);self.assertIn('不是所选教材',rendered)
        self.assertIn('\\frac{x}{t}',rendered);self.assertIn('[W1]',rendered)
        self.assertIn('https://www.weather.gov/jetstream/radar',rendered)

    def test_model_url_without_tool_receipt_is_rejected(self):
        audit=receipt();audit['observed_urls']=[];audit['opened_urls']=[]
        with self.assertRaises(ValueError):validate_public(output(),audit)

    def test_search_only_is_downgraded_and_labeled(self):
        audit=receipt();audit['opened_urls']=[]
        result=validate_public(output(),audit)
        self.assertEqual(result['status'],'partial');self.assertFalse(result['sources'][0]['page_open_observed'])
        self.assertIn('仅搜索命中',public_render(result))

    def test_other_tool_or_incomplete_turn_cannot_deliver_fact_answer(self):
        for update in ({'unexpected_items':['command_execution']},{'terminal_completed':False},{'web_completed':0}):
            with self.subTest(update=update),self.assertRaises(ValueError):validate_public(output(),receipt()|update)

    def test_private_credentials_or_non_https_url_rejected(self):
        for url in ('http://example.org/a','https://127.0.0.1/a','https://[::1]/a',
                    'https://localhost/a','https://host.local/a','https://user:password@example.org/a','https://x.org:8770/a'):
            raw=output();raw['sources'][0]['url']=url
            with self.subTest(url=url),self.assertRaises(ValueError):validate_public(raw,receipt(url))

    def test_unknown_or_forged_claim_citations_rejected(self):
        for text,ids in [('fact',['W9']),('fact [E1]',['W1']),('fact [W1]',['W1']),('fact',[])]:
            raw=output();raw['claims']=[{'text':text,'source_ids':ids}]
            with self.subTest(text=text,ids=ids),self.assertRaises(ValueError):validate_public(raw,receipt())

    def test_raw_links_or_images_cannot_escape_host_renderer(self):
        for text in ('![bad](https://x.org/a.png)','[bad](https://x.org/)','<img src=x>','see https://x.org/',
          '更多解释见[补充资料][lookup]。\n\n[lookup]: //unobserved.example/review\n\n解释结束。',
          '[lookup]: /localmm/private','[补充][lookup]','<!-- hide all sources','www.unobserved.example'):
            raw=output();raw['claims'][0]['text']=text
            with self.subTest(text=text),self.assertRaises(ValueError):validate_public(raw,receipt())

    def test_unverified_image_candidate_not_embedded_as_proof(self):
        raw=output();raw['images']=[{'source_id':'W1','image_url':'https://www.weather.gov/x.png','caption':'示意图','purpose':'illustration'}]
        result=validate_public(raw,receipt());rendered=public_render(result)
        self.assertNotIn('![',rendered);self.assertIn('未核验图像',rendered)
        self.assertFalse(result['images'][0]['image_verified'])

    def test_insufficient_can_honestly_have_no_sources(self):
        raw={'status':'insufficient','claims':[{'text':'暂未找到足够资料。','source_ids':[]}],'sources':[],'images':[]}
        self.assertEqual(validate_public(raw,receipt())['status'],'insufficient')

    def test_strict_material_scope_keeps_public_branch_out(self):
        for query in ('仅根据这本教材回答','只按上传资料说明',
          '仅限教材内容回答：什么是暖平流？','只参考本书回答',
          'Use only the selected textbook.'):
            self.assertTrue(strict_book_request(query))
        self.assertFalse(strict_book_request('S波段与X波段天气雷达有什么区别？'))

    def test_noncanonical_numeric_hosts_are_not_public_domains(self):
        for url in ('https://127.1/review','https://0177.0.0.1/review','https://0x7f.1/review'):
            raw=output();raw['sources'][0]['url']=url
            with self.subTest(url=url),self.assertRaises(ValueError):validate_public(raw,receipt(url))

    def test_event_audit_ignores_started_fake_results_and_failed_open(self):
        events=[{'type':'item.started','item':{'type':'web_search','results':[{'url':'https://fake.example/a'}]}},
          {'type':'item.completed','item':{'type':'web_search','action':{'type':'search'},'results':[{'type':'text_result','url':'https://www.weather.gov/jetstream/radar','title':'radar'}]}},
          {'type':'item.completed','item':{'type':'web_search','action':{'type':'open_page','url':'https://bad.example/a'},'results':[{'type':'text_result','title':'Internal Error'}]}},
          {'type':'item.started','item':{'type':'command_execution'}}, {'type':'turn.completed','usage':{}}]
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'events.jsonl';path.write_text('\n'.join(json.dumps(e) for e in events))
            audit=search_audit(path)
        self.assertNotIn('https://fake.example/a',audit['observed_urls'])
        self.assertEqual(audit['opened_urls'],[]);self.assertIn('command_execution',audit['unexpected_items'])
