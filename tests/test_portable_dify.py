"""Dify export contracts for a user's independent local backend."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import yaml

BACKEND = Path(__file__).resolve().parents[1]
BUILDER = BACKEND / 'build_user_chatflow.py'
SOURCE = BACKEND.parents[1] / 'apps/dify/localmm_rag_chatflow_v1.yml'
if not BUILDER.is_file():
    BUILDER = BACKEND / 'deploy/dify/build_user_chatflow.py'
    SOURCE = BUILDER.with_name('localmm_rag_chatflow_v1.yml')
SPEC = importlib.util.spec_from_file_location('portable_dify_builder', BUILDER)
builder = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(builder)

COMPOSE = {'services': {'web': {'environment': {
    'LOCALMM_BACKEND_URL': 'http://host.docker.internal:8770',
    'LOCALMM_APP_ID': '${LOCALMM_APP_ID:?Set the app ID}',
}}, 'ssrf_proxy': {'environment': {'LOCALMM_BACKEND_PORT':'8770'}, 'volumes': ['fixture-bind']}}}


class PortableDify(unittest.TestCase):
    @unittest.skipUnless(os.name=='nt' and shutil.which('pwsh'),'Windows PowerShell launcher')
    def test_serial_cancel_fence_is_explicit_and_limited_to_loopback(self):
        source=BACKEND/'deploy/dify/library-v4/start-backend.ps1'
        if not source.exists():
            source=BACKEND/'deploy/start-backend.ps1'
        with tempfile.TemporaryDirectory() as directory:
            # Expand Windows 8.3 aliases before passing a direct path to the launcher.
            root=Path(directory).resolve(strict=True)
            repo=root/'repo'
            entry=repo/'deploy/dify/library-v4/start-backend.ps1'
            entry.parent.mkdir(parents=True)
            shutil.copyfile(source,entry)
            server=repo/'src/localmm_rag/server.py'
            server.parent.mkdir(parents=True)
            server.touch()
            args=['pwsh','-NoProfile','-File',str(entry),'-ProjectPython',sys.executable,
                  '-RerankerPath',str(root),'-DataRoot',str(root/'private'),'-DryRun']
            implicit=subprocess.check_output(args)
            self.assertNotIn('--serial-ollama-cancel-fence',json.loads(implicit)['arguments'])
            enabled=subprocess.check_output([*args,'-SerialOllamaCancelFence'])
            self.assertIn('--serial-ollama-cancel-fence',json.loads(enabled)['arguments'])
            for endpoint in ('-EmbeddingApi','-GenerationApi'):
                invalid=subprocess.run([*args,'-SerialOllamaCancelFence',endpoint,'http://example.test:11434'],
                                       capture_output=True)
                self.assertNotEqual(invalid.returncode,0)

    def test_export_pins_same_nondefault_loopback_port_and_keeps_scopes(self):
        original = yaml.safe_load(SOURCE.read_text(encoding='utf-8'))
        workflow, compose = builder.portable_documents(original, COMPOSE, 8872)
        env = compose['services']['web']['environment']
        nodes = {node['id']: node['data'] for node in workflow['workflow']['graph']['nodes']}
        self.assertEqual(nodes['request']['url'], env['LOCALMM_BACKEND_URL'] + '/chat')
        self.assertEqual(env['LOCALMM_BACKEND_URL'], 'http://host.docker.internal:8872')
        self.assertEqual(compose['services']['ssrf_proxy']['environment']['LOCALMM_BACKEND_PORT'],'8872')
        self.assertEqual(env['LOCALMM_APP_ID'], COMPOSE['services']['web']['environment']['LOCALMM_APP_ID'])
        self.assertEqual(COMPOSE['services']['web']['environment']['LOCALMM_BACKEND_URL'],
                         'http://host.docker.internal:8770')
        self.assertEqual(workflow['app']['mode'], 'advanced-chat')
        self.assertEqual(workflow['dependencies'], [])
        selectors = {item['variable']: item['value_selector'] for item in nodes['encode']['variables']}
        self.assertEqual(selectors['note_actor_id'], ['sys', 'user_id'])
        self.assertEqual(selectors['note_conversation_id'], ['sys', 'conversation_id'])
        self.assertEqual(selectors['temporary_document_ids_json'], ['start', 'temporary_document_ids_json'])
        namespace = {}
        exec(nodes['encode']['code'], namespace)
        actor, conversation = '11111111-1111-4111-8111-111111111111', '22222222-2222-4222-8222-222222222222'
        encoded = namespace['main']('这是我刚上传的资料吗？', note_actor_id=actor, note_conversation_id=conversation,
                                    temporary_document_ids_json=json.dumps(['a' * 32]))
        payload = json.loads(encoded['payload'])
        self.assertEqual(payload['note_context'], {'owner_id': actor, 'conversation_id': conversation})
        self.assertEqual(payload['temporary_document_ids'], ['a' * 32])
        self.assertIs(payload['allow_codex'], False)

    def test_rejects_wrong_app_type_and_invalid_deployment_port(self):
        original = yaml.safe_load(SOURCE.read_text(encoding='utf-8'))
        with self.assertRaises(ValueError):
            builder.portable_documents(original, COMPOSE, 1024)
        original['app']['mode'] = 'workflow'
        with self.assertRaises(ValueError):
            builder.portable_documents(original, COMPOSE, 8770)

    def test_cli_finds_packaged_templates_without_private_paths(self):
        artifacts=os.environ.get('LOCALMM_BOOK_TEST_ARTIFACTS')
        if artifacts:
            Path(artifacts).mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=artifacts) as folder:
            flow,overlay=(Path(folder)/name for name in ('flow.yml','overlay.yml'))
            with patch.object(sys,'argv',['build_user_chatflow','--output',str(flow),'--compose-output',str(overlay)]):
                builder.main()
            document=yaml.safe_load(flow.read_text(encoding='utf-8'))
            compose=yaml.safe_load(overlay.read_text(encoding='utf-8'))
            self.assertEqual(document['app']['name'],'LocalMM-RAG V4 本地学习助手')
            self.assertEqual(compose['services']['web']['environment']['LOCALMM_BACKEND_URL'],
                             'http://host.docker.internal:8770')
