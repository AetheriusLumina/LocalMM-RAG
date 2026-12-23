"""Execute the DSL's encoder: choices must survive every turn and JSON quoting."""
import importlib.util
import json
from pathlib import Path
import unittest

TEST_ROOT=Path(__file__).resolve().parents[1]
BUILDER=TEST_ROOT/'build_user_chatflow.py'
# The same executable contract ships in the private workspace and public repo.
if BUILDER.is_file():
    DSL_SOURCE=TEST_ROOT.parent/'dify/localmm_rag_chatflow_v1.yml'
    FIXTURES=BUILDER.parents[3]/'benchmark/experiments/UI-20261015-001/frontend/build-source/web/app/components/localmm-chat/__tests__/delivery-contract.json'
else:
    BUILDER=TEST_ROOT/'deploy/dify/build_user_chatflow.py'
    DSL_SOURCE=BUILDER.parent/'localmm_rag_chatflow_v1.yml'
    FIXTURES=BUILDER.parent/'frontend-overlay/web/app/components/localmm-chat/__tests__/delivery-contract.json'


class UserChatflowTests(unittest.TestCase):
    def test_cancellation_capability_crosses_dsl_as_transport_only(self):
        spec=importlib.util.spec_from_file_location('user_builder_cancel',BUILDER)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        scope={};exec(module.ENCODE,scope)
        control={'request_id':'a'*32,'cancel_token':'b'*64}
        encoded=scope['main']('普通问题',request_control_json=json.dumps(control))['payload']
        self.assertEqual(json.loads(encoded)['request_control'],control)
        for value in ('{}','[]',json.dumps({**control,'path':'bad'}),json.dumps({**control,'cancel_token':'short'})):
            with self.subTest(value=value),self.assertRaises(ValueError):scope['main']('普通问题',request_control_json=value)
        configured=module.configure(module.yaml.safe_load(DSL_SOURCE.read_text(encoding='utf-8')))
        nodes={node['id']:node['data'] for node in configured['workflow']['graph']['nodes']}
        self.assertIn({'variable':'request_control_json','value_selector':['start','request_control_json']},nodes['encode']['variables'])
        scope={};exec(module.DECODE,scope)
        self.assertEqual(scope['main']('{"status":"cancelled","answer":"已取消。"}',200)['answer'],
                         '已取消。\n\n<!-- localmm-delivery:v1:cancelled -->')

    def test_current_image_ids_cross_dsl_without_filesystem_paths(self):
        spec=importlib.util.spec_from_file_location('user_builder_images',BUILDER)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        scope={};exec(module.ENCODE,scope)
        raw=scope['main']('解释图片',attachment_ids_json=json.dumps(['a'*32]))['payload']
        self.assertEqual(json.loads(raw)['attachment_ids'],['a'*32])
        configured=module.configure(module.yaml.safe_load(DSL_SOURCE.read_text(encoding='utf-8')))
        node=next(item for item in configured['workflow']['graph']['nodes'] if item['id']=='encode')
        self.assertIn({'variable':'attachment_ids_json','value_selector':['start','attachment_ids_json']},node['data']['variables'])
        for value in ('["../private.png"]','["'+('a'*32)+'","'+('a'*32)+'"]','{}','[1]'):
            with self.subTest(value=value),self.assertRaises(ValueError):scope['main']('解释',attachment_ids_json=value)

    def test_configured_decoder_matches_frontend_delivery_fixtures(self):
        # A workflow can succeed even when the HTTP200 body reports an error.
        # Execute the configured DSL node rather than a test-only decoder copy.
        spec=importlib.util.spec_from_file_location('user_builder_delivery',BUILDER)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        document=module.yaml.safe_load(DSL_SOURCE.read_text(encoding='utf-8'))
        configured=module.configure(document)
        node=next(item for item in configured['workflow']['graph']['nodes'] if item['id']=='decode')
        scope={};exec(node['data']['code'],scope)
        for fixture in json.loads(FIXTURES.read_text(encoding='utf-8')):
            with self.subTest(name=fixture['name']):
                result=scope['main'](json.dumps(fixture['body'],ensure_ascii=False),fixture['http_status'])
                self.assertEqual(result,{'answer':fixture['decoded']})

    def test_context_json_crosses_dsl_without_becoming_evidence(self):
        spec=importlib.util.spec_from_file_location('user_builder_context',BUILDER)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        scope={};exec(module.ENCODE,scope)
        context={'messages':[{'role':'user','content':'什么是冷锋？'},{'role':'assistant','content':'旧答'}],'omitted_messages':0}
        raw=scope['main']('它为什么？',conversation_context_json=json.dumps(context))['payload']
        self.assertEqual(json.loads(raw)['conversation'],context)
        with self.assertRaises(ValueError):scope['main']('question',conversation_context_json='{"messages":[],"omitted_messages":true}')
    def test_selected_book_versions_survive_the_workflow_encoder(self):
        spec=importlib.util.spec_from_file_location('user_builder_books',BUILDER)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        scope={};exec(module.ENCODE,scope)
        selected=[{'book_id':'book_a','version':'v1'}]
        raw=scope['main']('question',book_selections_json=json.dumps(selected))['payload']
        self.assertEqual(json.loads(raw)['book_selections'],selected)
        self.assertEqual(json.loads(scope['main']('question',book_selections_json='[]')['payload'])['book_selections'],[])
        for raw in ('null','{}','["book_a"]','[{"book_id":"book_a"}]','not json'):
            with self.subTest(raw=raw), self.assertRaises(ValueError): scope['main']('question',book_selections_json=raw)

    def test_optional_config_is_encoded_without_corrupting_query(self):
        self.assertTrue(BUILDER.is_file(),'An importable reproducible user Chatflow is required')
        spec=importlib.util.spec_from_file_location('user_builder',BUILDER)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        scope={};exec(module.ENCODE,scope)
        raw=scope['main']('a"b\nc','gpt-6-luna','high','true')['payload']
        self.assertEqual(json.loads(raw),{'query':'a"b\nc','codex':{'model':'gpt-6-luna','reasoning_effort':'high'},'allow_codex':True})
        self.assertEqual(json.loads(scope['main']('a',None,None)['payload']),{'query':'a','allow_codex':False})
        with self.assertRaises(ValueError):scope['main']('a','gpt-6-luna','')
        with self.assertRaises(ValueError):scope['main']('a','','','maybe')


if __name__=='__main__':unittest.main()
