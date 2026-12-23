"""Empty-data startup contracts; fake clients, real engine/source boundaries."""
import copy
import hashlib
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import uuid

BACKEND=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BACKEND/'src'))
from localmm_rag.engine import RagEngine


class LibraryBootstrapTests(unittest.TestCase):
    def root(self):
        exported=(BACKEND/'tools/providers/mineru_http.py').is_file()
        base=Path(os.environ.get('LOCALMM_BOOK_TEST_ARTIFACTS') or str(
            BACKEND/'.test-artifacts/bootstrap' if exported else BACKEND.parents[2]/'benchmark/experiments/BOOT-20261019-001/tests'))
        root=base/uuid.uuid4().hex;root.mkdir(parents=True,exist_ok=False)
        return root

    def test_empty_bootstrap_requires_no_legacy_book_index_or_annotations(self):
        from localmm_rag.library_bootstrap import create_library_engine
        root=self.root()
        fake_generator=SimpleNamespace(model='local-test',identity={'digest':'a'*64},
            generate=lambda *a,**k:self.fail('No inference on empty library'))
        with patch('localmm_rag.library_bootstrap.LocalGenerator',return_value=fake_generator),\
             patch('localmm_rag.library_bootstrap.LocalReranker') as reranker,\
             patch('localmm_rag.library_bootstrap.validate_reranker_directory',return_value={'revision':'test'}),\
             patch('localmm_rag.library_bootstrap.CodexFallback') as fallback,\
             patch.object(RagEngine,'__init__',side_effect=AssertionError('Must not initialize legacy source')):
            engine=create_library_engine(root,reranker_path=root/'model',model='local-test')
            reply=engine.chat('什么是冷锋？',allow_codex=True)
        self.assertEqual(reply['status'],'insufficient')
        self.assertEqual(reply['answered_by']['backend'],'system')
        self.assertFalse(reply['requires_network'])
        self.assertIsNone(engine.pdf)
        self.assertEqual(engine.index.chunks,{})
        self.assertIsNone(engine.fallback)
        self.assertFalse(list(root.rglob('*.pdf')))
        fallback.assert_not_called()
        reranker.return_value.score.assert_not_called()

    def test_reranker_files_missing_weights_or_changed_bytes_cannot_start(self):
        from localmm_rag.model_integrity import validate_reranker_directory
        root=self.root()
        config={'model_type':'qwen3','architectures':['Qwen3ForCausalLM'],
                'hidden_size':1024,'num_hidden_layers':28,'vocab_size':151669}
        config_bytes=json.dumps(config).encode()
        (root/'config.json').write_bytes(config_bytes)
        weight=b'authored-weight-placeholder'
        expected={'config.json':{'sha256':hashlib.sha256(config_bytes).hexdigest(),'size':len(config_bytes)},
                  'model.safetensors':{'sha256':hashlib.sha256(weight).hexdigest(),'size':len(weight)}}
        with patch('localmm_rag.model_integrity.PINNED_FILES',expected):
            with self.assertRaises(ValueError):validate_reranker_directory(root)
            (root/'model.safetensors').write_bytes(weight)
            self.assertEqual(validate_reranker_directory(root)['repo_id'],'Qwen/Qwen3-Reranker-0.6B')
            (root/'model.safetensors').write_bytes(b'x'*len(weight))
            with self.assertRaises(ValueError):validate_reranker_directory(root)

    def test_wrong_architecture_rejected_even_with_matching_fixture_bytes(self):
        from localmm_rag.model_integrity import validate_reranker_directory
        root=self.root();raw=b'{"model_type":"llama","architectures":["Other"]}'
        (root/'config.json').write_bytes(raw)
        with patch('localmm_rag.model_integrity.PINNED_FILES',
                   {'config.json':{'sha256':hashlib.sha256(raw).hexdigest(),'size':len(raw)}}):
            with self.assertRaises(ValueError):validate_reranker_directory(root)

    def test_invalid_bootstrap_configuration_fails_before_model_clients(self):
        from localmm_rag.library_bootstrap import create_library_engine
        for kwargs in ({'time_budget':0},{'embedding_api':'https://example.com'},
                       {'generation_api':'http://192.0.2.1:11436'},
                       {'embedding_api':'http://user:secret@127.0.0.1:11435'},
                       {'embedding_api':'http://127.0.0.1:11435/private'}):
            with patch('localmm_rag.library_bootstrap.LocalGenerator') as client:
                with self.assertRaises(ValueError):create_library_engine(self.root(),reranker_path=Path('model'),**kwargs)
                client.assert_not_called()

    def test_selected_ready_book_does_not_retain_empty_bootstrap_reply(self):
        # A selected-book binding has its own nonempty book_profiles. The
        # bootstrap marker can remain inherited without intercepting a query.
        engine=RagEngine.__new__(RagEngine)
        engine.library_only=True;engine.book_profiles={'book@v1':{}}
        with patch.object(engine,'retrieve',side_effect=RuntimeError('selected retrieval reached')):
            with self.assertRaisesRegex(RuntimeError,'selected retrieval reached'):
                engine._chat('问题',{})

    def test_portable_cli_enables_notes_without_the_private_codex_bridge(self):
        from localmm_rag import server
        root = self.root()
        tools = root / 'tools'
        (tools / 'providers').mkdir(parents=True)
        for name in ('providers/mineru_http.py', 'normalize_mineru4.py'):
            (tools / name).touch()
        args = ['localmm', '--library-only', '--work-root', str(root),
                '--library-root', str(root / 'library'), '--tools-root', str(tools),
                '--reranker-path', str(root / 'model'), '--notes-root', str(root / 'notes')]
        with patch.object(sys, 'argv', args), \
             patch('localmm_rag.library_bootstrap.create_library_engine') as create, \
             patch('localmm_rag.public_chat.configure_public_lookup') as configure, \
             patch.object(server, 'serve') as serve:
            server.main()
        configure.assert_not_called()
        self.assertIs(serve.call_args.kwargs['codex_enabled'], False)
        self.assertEqual(serve.call_args.kwargs['notes_root'], root / 'notes')
        self.assertTrue(serve.call_args.kwargs['notes_review_enabled'])
        self.assertEqual(serve.call_args.kwargs['notes_recall_policy']['limit'], 3)

    def test_notes_cannot_use_the_same_directory_as_a_source_store(self):
        from localmm_rag import server
        root = self.root()
        with self.assertRaisesRegex(ValueError, 'separate'):
            server.serve(SimpleNamespace(), 8771, library_root=root / 'books',
                         notes_root=root / 'books' / 'notes')

    def test_portable_public_lookup_requires_an_explicit_complete_runtime(self):
        import contextlib
        import io
        from localmm_rag import server
        with patch.object(sys,'argv',['localmm','--library-only','--work-root','unused',
                                     '--enable-public-lookup','--codex-wsl-home','/home/operator']), \
             patch('localmm_rag.library_bootstrap.create_library_engine') as create, \
             contextlib.redirect_stderr(io.StringIO()) as error:
            with self.assertRaises(SystemExit) as raised:
                server.main()
        self.assertEqual(raised.exception.code,2)
        self.assertIn('All three',error.getvalue())
        create.assert_not_called()


if __name__=='__main__':unittest.main()
