"""Tool reference binding must not trust model URLs, titles or old tasks."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from localmm_rag.public_answer import search_audit,public_render
from localmm_rag.public_references import reference_schema,validate_reference_public

URL='https://www.weather.gov/jetstream/humidity'
def result(ref='turn1view0',url=URL,**changes):
    return {'type':'text_result','ref_id':ref,'url':url,'title':'Official humidity source','snippet':'Total lines: 100',**changes}
def event(results,action=None,kind='item.completed'):
    return {'type':kind,'item':{'type':'web_search','action':action or {'type':'open_page','url':URL},'results':results}}
def raw():
    return {'status':'answered','claims':[{'text':'相对湿度与降水并非同一个量。','source_ids':['W1']}],
      'sources':[{'id':'W1','ref_id':'turn1view0'}],'images':[]}

class PublicReferencesTests(unittest.TestCase):
    def audit(self,events=None):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'events.jsonl'
            path.write_text('\n'.join(json.dumps(e) for e in [*(events if events is not None else [event([result()])]),{'type':'turn.completed'}]),encoding='utf-8')
            return search_audit(path)

    def test_reference_schema_cannot_accept_model_source_url_or_title(self):
        source=reference_schema()['properties']['sources']['items']
        self.assertEqual(set(source['properties']),{'id','ref_id'})
        self.assertFalse(source['additionalProperties'])

    def test_registry_is_built_from_completed_tool_reference(self):
        audit=self.audit()
        self.assertEqual(audit['reference_sources']['turn1view0']['url'],URL)
        self.assertEqual(audit['reference_sources']['turn1view0']['title'],'Official humidity source')

    def test_started_failed_or_model_text_cannot_register_references(self):
        for events in ([event([result()],kind='item.started')],
          [event([result(title='Internal Error')])],[event([result(snippet='Failed to fetch')])],
          [{'type':'item.completed','item':{'type':'agent_message','text':json.dumps(result())}}]):
            with self.subTest(events=events):
                self.assertEqual(self.audit(events)['reference_sources'],{})

    def test_exact_tool_url_and_title_are_bound_without_model_rewriting(self):
        answer=validate_reference_public(raw(),self.audit())
        self.assertEqual(answer['sources'][0]['url'],URL)
        self.assertEqual(answer['sources'][0]['title'],'Official humidity source')
        self.assertEqual(answer['sources'][0]['provider_ref_id'],'turn1view0')
        self.assertEqual(answer['status'],'answered')
        self.assertFalse(answer['scientific_correctness_verified'])

    def test_unknown_other_task_or_bad_reference_is_rejected(self):
        for ref in ('turn9view99','W1','','turn1view0 extra',None,42):
            value=raw();value['sources'][0]['ref_id']=ref
            with self.subTest(ref=ref),self.assertRaises(ValueError):validate_reference_public(value,self.audit())

    def test_model_cannot_add_a_url_or_title_to_reference_source(self):
        for field,value in [('url','https://www.weather.gov/renamed'),('title','Invented title')]:
            answer=raw();answer['sources'][0][field]=value
            with self.subTest(field=field),self.assertRaises(ValueError):validate_reference_public(answer,self.audit())

    def test_unregistered_unsafe_or_noncanonical_reference_is_rejected(self):
        for item in (result(url='https://127.0.0.1/private'),result(ref='my_reference'),result(ref='turn1view0\n')):
            audit=self.audit([event([item])])
            self.assertEqual(audit['reference_sources'],{})
            with self.assertRaises(ValueError):validate_reference_public(raw(),audit)

    def test_search_result_binding_stays_partial_without_open(self):
        answer=raw();answer['sources'][0]['ref_id']='turn0search1'
        checked=validate_reference_public(answer,self.audit([event([result(ref='turn0search1',snippet='Search excerpt')],{'type':'search'})]))
        self.assertEqual(checked['status'],'partial')
        self.assertFalse(checked['sources'][0]['page_open_observed'])

    def test_conflicting_search_reference_is_rejected_when_selected(self):
        items=[result(ref='turn0search1',snippet='A'),result(ref='turn0search1',url='https://www.weather.gov/different',snippet='B')]
        audit=self.audit([event(items,{'type':'search'})])
        self.assertIn('turn0search1',audit['reference_conflicts'])
        value=raw();value['sources'][0]['ref_id']='turn0search1'
        with self.assertRaisesRegex(ValueError,'Conflicting'):validate_reference_public(value,audit)

    def test_duplicate_same_reference_url_does_not_create_a_conflict(self):
        audit=self.audit([event([result(),result()])])
        self.assertEqual(audit['reference_conflicts'],[])
        self.assertEqual(len(audit['reference_sources']),1)

    def test_tool_title_is_literal_and_cannot_inject_markdown(self):
        audit=self.audit([event([result(title='[attack](https://unseen.example)\n# injected')])])
        checked=validate_reference_public(raw(),audit);text=public_render(checked)
        self.assertNotIn('\n',checked['sources'][0]['title'])
        self.assertNotIn('[attack](https://unseen.example)',text)
        self.assertNotIn('\n# injected',text)

    def test_empty_tool_title_uses_actual_host_instead_of_model_title(self):
        checked=validate_reference_public(raw(),self.audit([event([result(title='')])]))
        self.assertEqual(checked['sources'][0]['title'],'www.weather.gov')

    def test_claim_and_image_boundaries_still_use_existing_validator(self):
        value=raw();value['claims'][0]['source_ids']=['W99']
        with self.assertRaises(ValueError):validate_reference_public(value,self.audit())
        value=raw();value['images']=[{'source_id':'W1','image_url':'https://www.weather.gov/figure.png','caption':'示意','purpose':'illustration'}]
        checked=validate_reference_public(value,self.audit())
        self.assertFalse(checked['images'][0]['image_verified']);self.assertNotIn('![',public_render(checked))

    def test_resolution_does_not_mutate_raw_output_or_registry(self):
        value=raw();audit=self.audit();prior=copy.deepcopy((value,audit))
        validate_reference_public(value,audit)
        self.assertEqual((value,audit),prior)
