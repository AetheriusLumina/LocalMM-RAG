"""One durable ingestion worker, sharing the product GPU lock with chat."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import queue
import threading
import traceback
import uuid

from .ingestion import ingest_source


def validate_candidate_index(manifest, attempt, expected_digest):
    # Lazy import keeps the task/state contracts usable in a pure stdlib venv.
    from .retrieval import RetrievalIndex
    attempt = Path(attempt).resolve()
    corpus = (attempt/manifest['artifacts']['corpus']['path']).resolve()
    if not corpus.is_relative_to(attempt): raise ValueError('Candidate corpus escaped its attempt')
    index = RetrievalIndex(corpus.parent)
    if index.manifest['model_digest'] != expected_digest:
        raise ValueError('Candidate index differs from the configured embedding baseline')
    return {'corpus_sha256': index.source_sha, 'chunks': len(index.chunks), 'dense_rows': len(index.ids),
            'validation': 'actual_index_loader', 'inference_performed': False}


class LibraryRuntime:
    def __init__(self, store, work_root, gpu_lock, *, pipeline=None, candidate_validator=None, **options):
        self.store, self.root, self.gpu_lock = store, Path(work_root), gpu_lock
        self.pipeline = pipeline or ingest_source
        self.candidate_validator = candidate_validator or validate_candidate_index
        self.options = {'tools_root': self.root/'workspace/tools',
            'expected_embedding_digest': '7907646426070047a77226ac3e684fbbe8410524f7b4a74d02837e43f2146bab', **options}
        self.ready_extensions=('csv','pdf') if callable(self.options.get('native_pdf_renderer')) else ('pdf',)
        if callable(self.options.get('native_document_converter')):
            self.ready_extensions=tuple(sorted(set(self.ready_extensions)|{'docx','md'}))
        self.queue = queue.Queue()
        self.pending, self.pending_lock = set(), threading.Lock()
        self.thread, self.process_lock = None, None
        self.stopping = threading.Event()

    def run_one(self, task_id):
        task = self.store.get_task(task_id)
        if task['stage'] != 'queued': return
        try:
            with self.gpu_lock:
                # Re-check after waiting: no stale queued snapshot may restart work.
                task = self.store.get_task(task_id)
                if task['stage'] != 'queued': return
                try: upload = self.store.verify_upload(task['upload_id'])
                except (OSError, ValueError) as error:
                    error.ingestion_code = 'source_changed'
                    raise
                attempt = Path(task['attempt_root']).resolve()
                if not attempt.is_relative_to(Path(self.store.root).resolve()):
                    raise ValueError('Task attempt escaped the library root')
                def stage(name, details=None):
                    self.store.transition(task_id, name, details)
                manifest = self.pipeline(Path(upload['source_path']), attempt,
                    'book_' + upload['sha256'][:16], task['title'],
                    version='v_' + task['attempt_id'][:16], tier=task['tier'], on_stage=stage, **self.options)
                validation = self.candidate_validator(manifest, attempt, self.options['expected_embedding_digest'])
                self.store.transition(task_id, 'indexing', {'runtime_index_validation': validation})
                # The store independently rechecks full artifacts and coverage.
                self.store.register_book(task_id, manifest)
        except Exception as error:
            code = getattr(error, 'ingestion_code', getattr(error, 'code', 'ingestion_failed'))
            details = {'error_code': code, 'error_type': type(error).__name__, 'error': str(error),
                       'traceback': traceback.format_exc(), 'at': datetime.now(timezone.utc).isoformat()}
            folder = Path(self.store.root)/'worker-errors'
            folder.mkdir(parents=True, exist_ok=True)
            with (folder/(uuid.uuid4().hex+'.json')).open('x', encoding='utf-8') as stream:
                json.dump(details, stream, ensure_ascii=False, indent=2)
            self.store.transition(task_id, 'failed', details)

    def enqueue(self, task_id):
        task = self.store.get_task(task_id)
        if task['stage'] != 'queued': return
        with self.pending_lock:
            if task_id not in self.pending:
                self.pending.add(task_id)
                self.queue.put(task_id)

    def _loop(self):
        try:
            while not self.stopping.is_set():
                task_id = self.queue.get()
                if task_id is None: break
                try: self.run_one(task_id)
                finally:
                    with self.pending_lock: self.pending.discard(task_id)
        finally:
            self._unlock_process()

    def _lock_process(self):
        # OS ownership releases on crashes. Another server must not mark this
        # worker's live tasks interrupted simply by opening the same library.
        stream = (Path(self.store.root)/'worker.lock').open('a+b')
        if stream.tell() == 0: stream.write(b'1'); stream.flush()
        stream.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            stream.close()
            raise RuntimeError('Another library worker already owns this data root') from None
        self.process_lock = stream

    def _unlock_process(self):
        if self.process_lock is not None:
            self.process_lock.seek(0)
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(self.process_lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.process_lock.fileno(), fcntl.LOCK_UN)
            self.process_lock.close(); self.process_lock = None

    def start(self):
        if self.thread is not None: raise RuntimeError('Worker already started')
        self._lock_process()
        try:
            self.store.recover_incomplete()
            for task in self.store.list_tasks(): self.enqueue(task['task_id'])
            self.thread = threading.Thread(target=self._loop, name='localmm-library-worker', daemon=True)
            self.thread.start()
        except Exception:
            self._unlock_process()
            raise

    def stop(self, timeout=2):
        # Graceful shutdown is not request cancellation. Keep OS ownership until
        # active work ends; restart will mark interrupted attempts if we crash.
        self.stopping.set(); self.queue.put(None)
        if self.thread is not None: self.thread.join(timeout=timeout)
        return self.thread is None or not self.thread.is_alive()
