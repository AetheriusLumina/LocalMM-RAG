"""Personal note attribution is transported from Dify system variables."""
import importlib.util
import json
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
BUILDER=ROOT/'build_user_chatflow.py'
if BUILDER.is_file():DSL_SOURCE=ROOT.parent/'dify/localmm_rag_chatflow_v1.yml'
else:
    BUILDER=ROOT/'deploy/dify/build_user_chatflow.py';DSL_SOURCE=BUILDER.parent/'localmm_rag_chatflow_v1.yml'
spec=importlib.util.spec_from_file_location('notes_dsl_builder',BUILDER)
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


class NotesDSL(unittest.TestCase):
    def test_encoder_transports_both_canonical_system_ids(self):
        scope={};exec(module.ENCODE,scope)
        owner='11111111-1111-4111-8111-111111111111';conversation='33333333-3333-4333-8333-333333333333'
        body=json.loads(scope['main']('question',note_actor_id=owner,note_conversation_id=conversation)['payload'])
        self.assertEqual(body['note_context'],{'owner_id':owner,'conversation_id':conversation})

    def test_identity_is_not_an_editable_start_input(self):
        import yaml
        doc=yaml.safe_load(DSL_SOURCE.read_text(encoding='utf-8'))
        configured=module.configure(doc)
        nodes={n['id']:n['data'] for n in configured['workflow']['graph']['nodes']}
        encoded={v['variable']:v['value_selector'] for v in nodes['encode']['variables']}
        self.assertEqual(encoded['note_actor_id'],['sys','user_id'])
        self.assertEqual(encoded['note_conversation_id'],['sys','conversation_id'])
        self.assertNotIn('note_actor_id',[v['variable'] for v in nodes['start']['variables']])


if __name__=='__main__':unittest.main()
