"""Task lifecycle failures must never be rendered as ready documents."""
import copy
from pathlib import Path
import tempfile
import threading
import subprocess
import sys
import os
import unittest
from localmm_rag.library_runtime import LibraryRuntime


class FakeStore:
    def __init__(self, root):
        self.root = root
        self.task = {'task_id': 'a'*32, 'stage': 'queued', 'upload_id': 'b'*32,
            'attempt_id': 'c'*32, 'attempt_root': str(root/'attempt-1'), 'title': 'Synthetic book',
            'source_path': str(root/'source.pdf'), 'source_sha256': 'd'*64, 'tier': 'auto'}
        self.calls = []
    def get_task(self, ident): return copy.deepcopy(self.task)
    def verify_upload(self, ident):
        self.calls.append('verified')
        return {'source_path': self.task['source_path'], 'sha256': self.task['source_sha256']}
    def transition(self, ident, stage, details=None):
        self.calls.append(stage); self.task['stage'] = stage
        self.task['details'] = details or {}
        return self.get_task(ident)
    def register_book(self, ident, manifest):
        self.calls.append('registered'); self.task['stage'] = 'ready'
        return manifest
    def recover_incomplete(self): self.calls.append('recovered')
    def list_tasks(self): return [self.get_task(self.task['task_id'])]


class LibraryRuntimeTests(unittest.TestCase):
    def setUp(self):
        # Keep test-only temp work in the configured project, not shared sandbox Temp.
        root = Path(__file__).resolve().parents[1]/'.test-artifacts/library-runtime'
        root.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=root)
        self.addCleanup(self.temp.cleanup)
        self.store = FakeStore(Path(self.temp.name))
        self.lock = threading.Lock()

    def test_worker_verifies_source_and_uses_shared_gpu_lock_before_registering(self):
        def pipeline(source, root, book_id, title, **options):
            self.assertTrue(self.lock.locked())
            self.assertEqual(self.store.calls[0], 'verified')
            options['on_stage']('parsing', {})
            options['on_stage']('normalizing', {})
            options['on_stage']('indexing', {})
            return {'source_sha256': self.store.task['source_sha256']}
        def checked(manifest, root, digest):
            self.store.calls.append('index_checked')
            return {'validation': 'simulated_loader_boundary'}
        runtime = LibraryRuntime(self.store, self.store.root, self.lock, pipeline=pipeline, candidate_validator=checked)
        runtime.run_one(self.store.task['task_id'])
        self.assertEqual(self.store.task['stage'], 'ready')
        self.assertEqual(self.store.calls[-1], 'registered')
        self.assertIn('index_checked', self.store.calls)
        self.assertFalse(self.lock.locked())

    def test_failure_keeps_private_details_and_never_registers(self):
        def fail(*args, **kwargs): raise RuntimeError('PRIVATE source path and parser output')
        runtime = LibraryRuntime(self.store, self.store.root, self.lock, pipeline=fail)
        runtime.run_one(self.store.task['task_id'])
        self.assertEqual(self.store.task['stage'], 'failed')
        self.assertNotIn('registered', self.store.calls)
        self.assertFalse(self.lock.locked())
        self.assertIn('PRIVATE', str(self.store.task['details']))

    def test_ready_task_is_never_reprocessed(self):
        self.store.task['stage'] = 'ready'
        def fail(*args, **kwargs): self.fail('Already-ready task ran again')
        runtime = LibraryRuntime(self.store, self.store.root, self.lock, pipeline=fail)
        runtime.run_one(self.store.task['task_id'])
        self.assertEqual(self.store.calls, [])

    def test_changed_upload_is_failed_before_any_parser_call(self):
        def fail_verify(ident): raise ValueError('Changed source')
        self.store.verify_upload = fail_verify
        def fail(*args, **kwargs): self.fail('Changed source was parsed')
        runtime = LibraryRuntime(self.store, self.store.root, self.lock, pipeline=fail)
        runtime.run_one(self.store.task['task_id'])
        self.assertEqual(self.store.task['stage'], 'failed')
        self.assertEqual(self.store.task['details']['error_code'], 'source_changed')

    def test_bad_index_is_not_registered_even_if_pipeline_returns_a_manifest(self):
        def pipeline(*args, **options):
            for stage in ('parsing', 'normalizing', 'indexing'): options['on_stage'](stage, {})
            return {'candidate': 'not an actual valid index'}
        def reject(*args): raise ValueError('Invalid index')
        runtime = LibraryRuntime(self.store, self.store.root, self.lock, pipeline=pipeline, candidate_validator=reject)
        runtime.run_one(self.store.task['task_id'])
        self.assertEqual(self.store.task['stage'], 'failed')
        self.assertNotIn('registered', self.store.calls)

    def test_process_lock_rejects_second_worker_before_recovery_and_releases_on_stop(self):
        self.store.task['stage'] = 'ready'
        runtime = LibraryRuntime(self.store, self.store.root, self.lock)
        runtime.start()
        self.addCleanup(runtime.stop)
        code = '''
import sys, threading
from pathlib import Path
from localmm_rag.library_runtime import LibraryRuntime
class Store:
    root = Path(sys.argv[1])
    def recover_incomplete(self): raise AssertionError('Second process recovered live tasks')
    def list_tasks(self): return []
worker = LibraryRuntime(Store(), Store.root, threading.Lock())
try: worker.start()
except RuntimeError: print('exclusive owner rejected'); sys.exit(0)
raise AssertionError('Second worker acquired a live root')
'''
        result = subprocess.run([sys.executable, '-B', '-c', code, str(self.store.root)],
                                capture_output=True, text=True, timeout=15,
                                env={**os.environ, 'PYTHONPATH': str(Path(__file__).resolve().parents[1]/'src')})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('exclusive owner rejected', result.stdout)
        self.assertTrue(runtime.stop())
        replacement = LibraryRuntime(self.store, self.store.root, self.lock)
        replacement.start()
        self.assertTrue(replacement.stop())


if __name__ == '__main__': unittest.main()
