"""Durable thin-layer ingestion state around existing parsers and index builders.

SQLite commits CURRENT task state, append-only events and ready registration in
one transaction. Original uploads and per-attempt worker artifacts are retained.
Only internal workers may transition/register; HTTP must expose public_record.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path, PureWindowsPath
import re
import sqlite3
import uuid
import os

from .corpus_v2 import audit_coverage
from .indexing import index_signature


MAX_UPLOAD_BYTES = 128 * 1024 * 1024  # Project limit, not a MinerU service quota.
SUPPORTED_EXTENSIONS = frozenset({'pdf', 'png', 'jpg', 'jpeg', 'txt', 'md', 'docx', 'pptx', 'xlsx', 'csv'})
STAGES = frozenset({'queued', 'parsing', 'normalizing', 'indexing', 'ready', 'failed', 'interrupted'})
ACTIVE = frozenset({'parsing', 'normalizing', 'indexing'})
NEXT = {'queued': 'parsing', 'parsing': 'normalizing', 'normalizing': 'indexing'}
REQUIRED_ARTIFACTS = frozenset({'source', 'normalized', 'corpus', 'corpus_manifest', 'coverage',
                                'bm25_index', 'bm25_manifest', 'dense_index', 'dense_manifest'})
ERROR_MESSAGES = {'parse_failed': '资料解析失败，原件和失败记录已保留。',
                  'native_document_invalid':'此Word/Markdown文件未通过结构、配图或转换校核，已暂停入库。原件和失败记录已保留；请补齐图片、处理不支持的对象，或转成PDF后上传。',
                  'dependency_missing': '解析依赖尚未就绪，请检查本地解析服务与配置后重试。',
                  'not_supported': '此格式尚未适配入库，请改用已支持的 PDF 资料。',
                  'native_csv_invalid':'CSV尚未通过完整性检查。当前支持UTF-8逗号分隔、能完整放入一页浏览PDF的表格；原件和失败记录已保留。',
                  'invalid_source': '原文件不可用或身份核验失败，请重新添加资料。',
                  'normalization_failed': '资料质量检查未通过，尚未加入可问资料。',
                  'indexing_failed': '检索索引未通过检查，可以重试。',
                  'source_changed': '原件身份已变化，请重新添加资料。',
                  'interrupted': '后台处理已中断，原件和处理记录已保留。',
                  'ingestion_failed': '资料处理失败，原件和处理记录已保留。'}
UPLOAD_PUBLIC = ('upload_id', 'filename', 'extension', 'bytes', 'sha256')
TASK_PUBLIC = ('task_id', 'stage', 'title', 'library_id', 'upload_id', 'filename', 'attempt',
               'parent_task_id', 'created_at', 'updated_at', 'error_code', 'error_message', 'book_id', 'version')
BOOK_PUBLIC = ('book_id', 'version', 'title', 'library_id', 'status', 'source_sha256', 'source_kind', 'locator_kind')
_HEX = re.compile(r'^[0-9a-f]{64}$')
_ID = re.compile(r'^[0-9a-f]{32}$')
_SLUG = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,95}$')
_DEVICES = {'CON', 'PRN', 'AUX', 'NUL'} | {p + str(n) for p in ('COM', 'LPT') for n in range(1, 10)}


def _now():
    return datetime.now(timezone.utc).isoformat()


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def _slug(value):
    if (not isinstance(value, str) or not _SLUG.fullmatch(value) or value.endswith('.')
            or value.split('.', 1)[0].upper() in _DEVICES):
        raise ValueError('Invalid library/book/version identifier')
    return value


def _ident(value):
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError('Invalid upload/task identifier')
    return value


def _contained(root, relative):
    return _below_resolved(Path(root).resolve(), relative)


def _below_resolved(root, relative):
    """Only for a root already resolved in this verification pass."""
    if not isinstance(relative, str) or not relative:
        raise ValueError('Expected a relative artifact path')
    relative = relative.replace('\\', '/')
    if Path(relative).is_absolute() or PureWindowsPath(relative).drive or '..' in relative.split('/'):
        raise ValueError('Artifact path must stay inside its declared root')
    target = (root / relative).resolve()
    if target == root or not target.is_relative_to(root):
        raise ValueError('Artifact resolves outside its declared root')
    return target


def _check_source_locators(root, locators, original):
    """Every chunk must refer to the verified file. Resolve unique spellings per check."""
    if not locators or any(not isinstance(path, str) or not path for path in locators):
        raise ValueError('Invalid normalized/corpus locator')
    for path in dict.fromkeys(locators):
        if _contained(root, path) != original:
            raise ValueError('Normalized/corpus locators do not bind the attempt original')


class LibraryStore:
    def __init__(self, root: Path, *, max_upload_bytes=MAX_UPLOAD_BYTES, supported_extensions=None):
        if type(max_upload_bytes) is not int or max_upload_bytes < 1:
            raise ValueError('Invalid project upload limit')
        extensions = SUPPORTED_EXTENSIONS if supported_extensions is None else {
            str(extension).lower().lstrip('.') for extension in supported_extensions}
        if not extensions or not set(extensions) <= SUPPORTED_EXTENSIONS:
            raise ValueError('Unknown upload format policy')
        self.max_upload_bytes = max_upload_bytes
        self.supported_extensions = tuple(sorted(extensions))
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        for name in ('uploads', 'tasks'):
            self._path(name).mkdir(exist_ok=True)
        with self._db(write=True) as db:
            db.execute('CREATE TABLE IF NOT EXISTS uploads(upload_id TEXT PRIMARY KEY, record TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS tasks(task_id TEXT PRIMARY KEY, record TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS events(task_id TEXT NOT NULL REFERENCES tasks(task_id), seq INTEGER NOT NULL, record TEXT NOT NULL, PRIMARY KEY(task_id,seq))')
            db.execute('CREATE TABLE IF NOT EXISTS books(book_id TEXT NOT NULL, version TEXT NOT NULL, record TEXT NOT NULL, PRIMARY KEY(book_id,version))')

    def _path(self, relative):
        # Do not follow a replacement link at the store root after construction.
        if self.root.resolve() != self.root:
            raise ValueError('Configured store root changed after initialization')
        return _contained(self.root, relative)

    @contextmanager
    def _db(self, write=False):
        db = sqlite3.connect(self._path('library.sqlite3'), timeout=10)
        try:
            db.execute('PRAGMA foreign_keys=ON')
            if write:
                db.execute('BEGIN IMMEDIATE')
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def _upload(self, db, upload_id):
        row = db.execute('SELECT record FROM uploads WHERE upload_id=?', (_ident(upload_id),)).fetchone()
        if row is None:
            raise KeyError('Unknown upload')
        record = json.loads(row[0])
        record['source_path'] = str(self._path('uploads/' + upload_id + '/source.' + record['extension']))
        return record

    def _source_bytes(self, upload):
        content = self._path('uploads/' + upload['upload_id'] + '/source.' + upload['extension']).read_bytes()
        if len(content) != upload['bytes'] or hashlib.sha256(content).hexdigest() != upload['sha256']:
            raise ValueError('Uploaded source identity changed')
        return content

    def verify_upload(self, upload_id: str) -> dict:
        """Internal metadata after checking current original bytes, never a UI API."""
        with self._db() as db:
            upload = self._upload(db, upload_id)
        self._source_bytes(upload)
        return upload

    def read_source(self, upload_id: str) -> bytes:
        """Return the exact bytes checked, avoiding a check/reopen source race."""
        with self._db() as db:
            upload = self._upload(db, upload_id)
        return self._source_bytes(upload)

    def save_upload(self, filename: str, content: bytes) -> dict:
        if (not isinstance(filename, str) or not filename or len(filename) > 255
                or any(ord(c) < 32 for c in filename) or any(c in filename for c in '/\\:')
                or filename[-1] in ' .' or filename.split('.', 1)[0].upper() in _DEVICES):
            raise ValueError('Invalid display filename')
        extension = Path(filename).suffix.lower().lstrip('.')
        if extension not in self.supported_extensions or type(content) is not bytes or not 0 < len(content) <= self.max_upload_bytes:
            raise ValueError('Unsupported, empty or over-limit upload')
        upload_id = uuid.uuid4().hex
        folder = self._path('uploads/' + upload_id)
        folder.mkdir(exist_ok=False)
        source = self._path('uploads/' + upload_id + '/source.' + extension)
        # Exclusive creation preserves any previous attempt, even if registration
        # later fails. Orphan bytes are retained and are not a completed upload.
        with source.open('xb') as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        record = {'kind': 'upload', 'upload_id': upload_id, 'filename': filename, 'extension': extension,
                  'bytes': len(content), 'sha256': hashlib.sha256(content).hexdigest(),
                  'created_at': _now(), 'source_path': str(source)}
        self._source_bytes(record)
        with self._db(write=True) as db:
            db.execute('INSERT INTO uploads VALUES(?,?)', (upload_id, _json(record)))
        return record

    def _task(self, db, task_id, with_events=True):
        row = db.execute('SELECT record FROM tasks WHERE task_id=?', (_ident(task_id),)).fetchone()
        if row is None:
            raise KeyError('Unknown task')
        task = json.loads(row[0])
        _ident(task['attempt_id'])
        if type(task['attempt']) is not int or task['attempt'] < 1:
            raise ValueError('Invalid persisted attempt number')
        relative = task.get('attempt_relative_path')
        if relative is None:
            # Preserve earlier checkpoint layouts; changing new folder names must
            # never detach existing raw failure artifacts from their task.
            try:
                relative = Path(task['attempt_root']).relative_to(self.root).as_posix()
            except (TypeError, ValueError) as error:
                raise ValueError('Persisted attempt escaped this store') from error
        if not isinstance(relative, str) or not relative.startswith('tasks/' + task_id + '/'):
            raise ValueError('Persisted attempt belongs to another task')
        task['attempt_relative_path'] = relative
        task['attempt_root'] = str(self._path(relative))
        task['source_path'] = self._upload(db, task['upload_id'])['source_path']
        if with_events:
            task['events'] = [json.loads(row[0]) for row in db.execute(
                'SELECT record FROM events WHERE task_id=? ORDER BY seq', (task_id,))]
        return task

    def get_task(self, task_id: str) -> dict:
        with self._db() as db:
            return self._task(db, task_id)

    def list_tasks(self) -> list[dict]:
        with self._db() as db:
            return [self._task(db, row[0]) for row in db.execute('SELECT task_id FROM tasks ORDER BY rowid').fetchall()]

    def _event(self, db, task, stage, details):
        # The caller owns one SQLite write transaction for both writes.
        task['event_seq'] += 1
        task['stage'], task['updated_at'] = stage, _now()
        event = {'seq': task['event_seq'], 'stage': stage, 'created_at': task['updated_at'], 'details': details}
        db.execute('INSERT INTO events VALUES(?,?,?)', (task['task_id'], task['event_seq'], _json(event)))
        db.execute('UPDATE tasks SET record=? WHERE task_id=?', (_json(task), task['task_id']))

    def _new_task(self, db, upload, title, library_id, tier, parent=None):
        task_id, attempt_id = uuid.uuid4().hex, uuid.uuid4().hex
        attempt = parent['attempt'] + 1 if parent else 1
        # One UUID already isolates each retry task. A short attempt directory
        # avoids consuming Windows MAX_PATH twice before parser/index filenames.
        attempt_root = self._path('tasks/' + task_id + '/attempt-' + str(attempt))
        attempt_root.mkdir(parents=True, exist_ok=False)
        created = _now()
        task = {'kind': 'task', 'task_id': task_id, 'stage': 'queued', 'title': title, 'library_id': library_id,
                'tier': tier, 'upload_id': upload['upload_id'], 'filename': upload['filename'],
                'source_sha256': upload['sha256'], 'source_path': upload['source_path'],
                'attempt_id': attempt_id, 'attempt_root': str(attempt_root),
                'attempt_relative_path': attempt_root.relative_to(self.root).as_posix(),
                'attempt': attempt,
                'parent_task_id': parent['task_id'] if parent else None,
                'created_at': created, 'updated_at': created, 'error_code': None, 'error_message': None,
                'book_id': None, 'version': None, 'event_seq': 0}
        db.execute('INSERT INTO tasks VALUES(?,?)', (task_id, _json(task)))
        self._event(db, task, 'queued', {'parent_task_id': task['parent_task_id']})
        return self._task(db, task_id)

    def create_task(self, upload_id: str, title: str, library_id: str = 'default', tier: str = 'standard') -> dict:
        if not isinstance(title, str) or not title.strip() or len(title) > 200 or any(ord(c) < 32 for c in title):
            raise ValueError('Invalid book title')
        _slug(library_id)
        if tier not in ('auto', 'flash', 'basic', 'standard', 'advanced'):
            raise ValueError('Unknown parsing tier')
        with self._db(write=True) as db:
            upload = self._upload(db, upload_id)
            self._source_bytes(upload)
            for row in db.execute('SELECT record FROM books').fetchall():
                book = json.loads(row[0])
                if not book['simulated'] and book['library_id'] == library_id and book['source_sha256'] == upload['sha256']:
                    previous = self._task(db, book['task_id'], with_events=False)
                    self._validate_manifest(previous, book['manifest'], self._upload(db, previous['upload_id']))
                    return self._task(db, book['task_id'])
            return self._new_task(db, upload, title.strip(), library_id, tier)

    def transition(self, task_id: str, stage: str, details: dict | None = None) -> dict:
        if stage not in STAGES or stage == 'ready' or (details is not None and not isinstance(details, dict)):
            raise ValueError('Invalid worker stage/details; ready requires registration')
        details = {} if details is None else json.loads(_json(details))
        with self._db(write=True) as db:
            task = self._task(db, task_id, with_events=False)
            current = task['stage']
            if current in ('ready', 'failed', 'interrupted') or stage not in {current, NEXT.get(current), 'failed', 'interrupted'}:
                raise ValueError('Illegal task stage transition')
            if stage in ('failed', 'interrupted'):
                code = details.get('error_code', 'interrupted' if stage == 'interrupted' else 'ingestion_failed')
                task['error_code'] = code if code in ERROR_MESSAGES else 'ingestion_failed'
                task['error_message'] = ERROR_MESSAGES[task['error_code']]
            self._event(db, task, stage, details)
            return self._task(db, task_id)

    def retry_task(self, task_id: str) -> dict:
        with self._db(write=True) as db:
            parent = self._task(db, task_id, with_events=False)
            if parent['stage'] not in ('failed', 'interrupted'):
                raise ValueError('Only failed/interrupted tasks can be retried')
            upload = self._upload(db, parent['upload_id'])
            self._source_bytes(upload)
            # Historical failures remain in the audit trail after recovery.
            # Clicking one again must not parse an already verified source or
            # create parallel attempts for the same source/configuration.
            for row in db.execute('SELECT record FROM books').fetchall():
                book=json.loads(row[0])
                if (not book['simulated'] and book['library_id']==parent['library_id']
                        and book['source_sha256']==upload['sha256']):
                    previous=self._task(db,book['task_id'],with_events=False)
                    self._validate_manifest(previous,book['manifest'],self._upload(db,previous['upload_id']))
                    return self._task(db,book['task_id'])
            for row in db.execute('SELECT record FROM tasks ORDER BY rowid DESC').fetchall():
                candidate=json.loads(row[0])
                if (candidate['stage'] in ACTIVE | {'queued'}
                        and candidate.get('parent_task_id') is not None
                        and candidate['library_id']==parent['library_id']
                        and candidate['tier']==parent['tier']
                        and candidate['source_sha256']==upload['sha256']):
                    return self._task(db,candidate['task_id'])
            return self._new_task(db, upload, parent['title'], parent['library_id'], parent['tier'], parent)

    def recover_incomplete(self) -> list[dict]:
        """Call once on exclusive worker startup, never from an HTTP GET/constructor."""
        with self._db(write=True) as db:
            recovered = []
            for row in db.execute('SELECT task_id FROM tasks ORDER BY rowid').fetchall():
                task = self._task(db, row[0], with_events=False)
                if task['stage'] in ACTIVE:
                    task.update(error_code='interrupted', error_message=ERROR_MESSAGES['interrupted'])
                    self._event(db, task, 'interrupted', {'reason': 'worker_restart', 'previous_stage': task['stage']})
                    recovered.append(self._task(db, task['task_id']))
            return recovered

    def _artifacts(self, task, manifest):
        declarations = manifest.get('artifacts')
        if not isinstance(declarations, dict) or not REQUIRED_ARTIFACTS <= set(declarations):
            raise ValueError('Missing required ready artifacts')
        attempt = Path(task['attempt_root'])
        content, paths = {}, {}
        for name, item in declarations.items():
            if not isinstance(item, dict) or not isinstance(item.get('sha256'), str) or not _HEX.fullmatch(item['sha256']):
                raise ValueError('Missing artifact fingerprint')
            path = _contained(attempt, item.get('path'))
            data = path.read_bytes()
            if type(item.get('bytes')) is not int or item['bytes'] != len(data) or hashlib.sha256(data).hexdigest() != item['sha256']:
                raise ValueError('Artifact identity changed')
            content[name], paths[name] = data, path
        return content, paths

    def _validate_manifest(self, task, manifest, upload):
        if not isinstance(manifest, dict) or manifest.get('schema_version') != 'localmm-rag.book-ready.v1':
            raise ValueError('Unknown ready manifest contract')
        _slug(manifest.get('book_id'))
        _slug(manifest.get('version'))
        if type(manifest.get('simulated')) is not bool:
            raise ValueError('Ready manifest must declare simulation status')
        # Upload acceptance is separate from ready-format support. Native CSV
        # has a distinct original/generated-view contract; logical native pages
        # must never be silently presented as original PDF page numbers.
        native=(upload['extension']=='csv' and manifest.get('source_kind')=='csv' and manifest.get('locator_kind')=='rendered_pdf_page')
        native_document=(upload['extension'] in ('docx','md') and manifest.get('source_kind')==upload['extension']
            and manifest.get('locator_kind')=='rendered_pdf_candidates')
        if not native and not native_document and (upload['extension'] != 'pdf' or manifest.get('source_kind') != 'pdf' or manifest.get('locator_kind') != 'pdf_page'):
            raise ValueError('This source/locator format is not adapted for ready registration')
        original = self._source_bytes(upload)
        if manifest.get('source_sha256') != upload['sha256'] or task['source_sha256'] != upload['sha256']:
            raise ValueError('Ready source does not bind the task/upload')
        data, paths = self._artifacts(task, manifest)
        if data['source'] != original:
            raise ValueError('Attempt source copy differs from uploaded original')
        pdf_source=paths['source']
        if native_document:
            if 'rendered_pdf' not in paths or not data['rendered_pdf'].startswith(b'%PDF-'):
                raise ValueError('Native document requires its generated PDF view')
            pdf_source=paths['rendered_pdf']
        if native:
            from .native_csv import validate_csv_cells
            required={'rendered_pdf','conversion_proof','native_middle','rendered_pdf_counter'}
            if not required<=set(data):raise ValueError('Native original requires its complete PDF-view proof')
            pdf_source=paths['rendered_pdf'];pdf_sha=manifest.get('source_pdf_sha256')
            if (not data['rendered_pdf'].startswith(b'%PDF-') or pdf_sha!=manifest['artifacts']['rendered_pdf']['sha256']
                    or manifest.get('page_count')!=1):raise ValueError('Native PDF-view identity or page count differs')
            middle=json.loads(data['native_middle'].decode('utf-8-sig'))
            check=validate_csv_cells(original,middle);proof=json.loads(data['conversion_proof'].decode('utf-8-sig'))
            counter=json.loads(data['rendered_pdf_counter'].decode('utf-8-sig'))
            expected={'schema_version':'localmm-rag.native-pdf-view.v1','source_kind':'csv',
                'source_sha256':upload['sha256'],'source_pdf_sha256':pdf_sha,
                'native_middle_sha256':manifest['artifacts']['native_middle']['sha256'],
                'rendered_pdf_pages':1,'native_logical_pages':1,**check}
            if proof!=expected or counter.get('source_sha256')!=pdf_sha or counter.get('page_count')!=1:raise ValueError('Native conversion proof does not bind both sources')
        document, coverage, corpus_manifest, bm, dense = [json.loads(data[name].decode('utf-8-sig')) for name in
            ('normalized', 'coverage', 'corpus_manifest', 'bm25_manifest', 'dense_manifest')]
        chunks = [json.loads(line) for line in data['corpus'].decode('utf-8-sig').splitlines() if line.strip()]
        if native:
            from .native_csv import validate_normalized_csv
            validate_normalized_csv(original,middle,document)
        if native_document:
            from .native_document_ingestion import validate_native_ready
            validate_native_ready(original,upload['extension'],document,data,manifest,Path(task['attempt_root']))
        if not chunks or document.get('book', {}).get('book_id') != manifest['book_id'] or any(c.get('book_id') != manifest['book_id'] for c in chunks):
            raise ValueError('Corpus/book identity mismatch or empty corpus')
        source_locators = [document.get('source', {}).get('pdf')] + [c.get('source_pdf') for c in chunks]
        _check_source_locators(Path(task['attempt_root']), source_locators, pdf_source)
        if native and (_contained(Path(task['attempt_root']),document.get('source',{}).get('native'))!=paths['source']
                or document['source'].get('source_kind')!='csv' or document['source'].get('locator_kind')!='rendered_pdf_page'):
            raise ValueError('Normalized native source identity differs')
        if native_document and (_contained(Path(task['attempt_root']),document.get('source',{}).get('native'))!=paths['source']
                or document['source'].get('source_kind')!=upload['extension'] or document['source'].get('locator_kind')!='rendered_pdf_candidates'):
            raise ValueError('Normalized native document identity differs')
        recalculated = audit_coverage(document, chunks)
        if recalculated['passed'] is not True or coverage != recalculated or corpus_manifest.get('coverage_passed') is not True:
            raise ValueError('Normalized-to-corpus coverage failed')
        declarations = manifest['artifacts']
        if (corpus_manifest.get('book_id') != manifest['book_id']
                or corpus_manifest.get('inputs', {}).get('normalized', {}).get('sha256') != declarations['normalized']['sha256']
                or any(corpus_manifest.get('outputs', {}).get(filename, {}).get('sha256') != declarations[name]['sha256']
                       for name, filename in [('corpus', 'chunks.jsonl'), ('coverage', 'coverage.json')])):
            raise ValueError('Corpus manifest input/output binding mismatch')
        corpus_sha = declarations['corpus']['sha256']
        if any(index.get('source_sha256') != corpus_sha for index in (bm, dense)):
            raise ValueError('Index/corpus identity mismatch')
        lexical = [json.loads(line) for line in data['bm25_index'].decode('utf-8-sig').splitlines() if line.strip()]
        lexical_ids = [row.get('chunk_id') for row in lexical]
        all_ids = [row['chunk_id'] for row in chunks]
        dense_ids = [row['chunk_id'] for row in chunks if str(row.get('semantic_text') or '').strip()]
        counts = [bm.get('indexed_chunks'), dense.get('embedded_chunks'), dense.get('total_chunks'), dense.get('dimensions')]
        if any(type(count) is not int or count < 1 for count in counts):
            raise ValueError('Index dimensions/counts must be positive integers')
        if (not lexical or len(set(lexical_ids)) != len(lexical_ids) or not set(lexical_ids) <= set(all_ids)
                or any(not row.get('tokens') for row in lexical) or bm.get('indexed_chunks') != len(lexical)
                or not dense_ids or dense.get('embedded_chunks') != len(dense_ids) or dense.get('total_chunks') != len(chunks)
                or dense.get('truncate') is not False or not data['dense_index']
                or not isinstance(dense.get('model'), str) or not dense['model']
                or not isinstance(dense.get('model_digest'), str) or not _HEX.fullmatch(dense['model_digest'])):
            raise ValueError('Invalid lexical/dense completeness metadata')
        options = dense.get('embedding_options', {})
        if (set(options) != {'num_ctx', 'num_batch'} or any(type(n) is not int or n < 1 for n in options.values())
                or dense.get('signature') != index_signature(corpus_sha, dense['model_digest'], dense_ids, **options)):
            raise ValueError('Dense signature/options do not bind corpus/model/IDs')
        # File-level provenance is not numerical vector validation or inference.
        # The worker must run its existing model/index loader before registering.
        image_refs = [image for chunk in chunks for image in chunk.get('image_paths', [])]
        if manifest.get('assets_root') is not None or 'assets_manifest' in data or image_refs:
            if 'assets_manifest' not in data:
                raise ValueError('Parsed images require a bound asset manifest')
            assets_root = _contained(Path(task['attempt_root']), manifest.get('assets_root'))
            if not assets_root.is_dir():
                raise ValueError('Missing parsed asset root')
            asset_manifest = json.loads(data['assets_manifest'].decode('utf-8-sig'))
            if (not isinstance(asset_manifest, dict)
                    or asset_manifest.get('schema_version') != 'localmm-rag.assets.v1'
                    or _contained(Path(task['attempt_root']), asset_manifest.get('assets_root')) != assets_root
                    or not isinstance(asset_manifest.get('assets'), list)):
                raise ValueError('Asset manifest/root contract mismatch')
            # A reference and its manifest entry often name the exact same file.
            # Resolve each name only once here. Do not cache bytes or checks
            # between calls, or bypass validation on access to a source.
            paths_this_pass = {}
            def resolve_asset(name):
                if not isinstance(name, str):
                    raise ValueError('Expected a relative asset path')
                if name not in paths_this_pass:
                    paths_this_pass[name] = _below_resolved(assets_root, name)
                return paths_this_pass[name]
            referenced = {resolve_asset(image) for image in image_refs}
            verified = set()
            for item in asset_manifest['assets']:
                if (not isinstance(item, dict) or not isinstance(item.get('sha256'), str)
                        or not _HEX.fullmatch(item['sha256']) or type(item.get('bytes')) is not int
                        or item['bytes'] < 1 or type(item.get('referenced')) is not bool):
                    raise ValueError('Invalid asset fingerprint/metadata')
                path = resolve_asset(item.get('path'))
                if path in verified:
                    raise ValueError('Duplicate asset identity')
                image = path.read_bytes()
                if len(image) != item['bytes'] or hashlib.sha256(image).hexdigest() != item['sha256']:
                    raise ValueError('Parsed asset bytes changed')
                if path in referenced and item['referenced'] is not True:
                    raise ValueError('Corpus image incorrectly marked unreferenced')
                verified.add(path)
            if assets_root.resolve() != assets_root:
                raise ValueError('Asset directory changed during verification')
            if not referenced <= verified:
                raise ValueError('Corpus image is not covered by the bound asset manifest')
        return paths

    def register_book(self, task_id: str, manifest: dict) -> dict:
        # Deep copy JSON now; later caller mutations must not alter the version.
        manifest = json.loads(_json(manifest))
        with self._db(write=True) as db:
            task = self._task(db, task_id, with_events=False)
            if task['stage'] != 'indexing':
                raise ValueError('Only an indexing worker may register a ready version')
            upload = self._upload(db, task['upload_id'])
            paths = self._validate_manifest(task, manifest, upload)
            if db.execute('SELECT 1 FROM books WHERE book_id=? AND version=?', (manifest['book_id'], manifest['version'])).fetchone():
                raise ValueError('Book version already exists; refusing overwrite')
            book = {'kind': 'book', 'book_id': manifest['book_id'], 'version': manifest['version'],
                    'title': task['title'], 'library_id': task['library_id'], 'status': 'ready',
                    'source_sha256': upload['sha256'], 'source_kind': manifest['source_kind'],
                    'locator_kind': manifest['locator_kind'], 'simulated': manifest['simulated'],
                    'task_id': task_id, 'upload_id': task['upload_id'], 'book_root': task['attempt_root'],
                    'source_path': str(paths['source']), 'created_at': _now(), 'manifest': manifest}
            db.execute('INSERT INTO books VALUES(?,?,?)', (book['book_id'], book['version'], _json(book)))
            task.update(book_id=book['book_id'], version=book['version'], simulated=book['simulated'])
            self._event(db, task, 'ready', {'book_id': book['book_id'], 'version': book['version'], 'simulated': book['simulated']})
            return book

    def list_books(self) -> list[dict]:
        with self._db() as db:
            result = []
            for row in db.execute('SELECT record FROM books ORDER BY rowid').fetchall():
                book = json.loads(row[0])
                if not book['simulated']:
                    task = self._task(db, book['task_id'], with_events=False)
                    self._validate_manifest(task, book['manifest'], self._upload(db, book['upload_id']))
                    result.append(book)
            return result

    def get_book_version(self, book_id: str, version: str) -> dict:
        """Verify exactly the requested ready version, without reading other originals."""
        with self._db() as db:
            row = db.execute('SELECT record FROM books WHERE book_id=? AND version=?',
                             (_slug(book_id), _slug(version))).fetchone()
            if row is None:
                raise KeyError('Unknown book version')
            book = json.loads(row[0])
            if (book['simulated'] or book['status'] != 'ready'
                    or (book['book_id'], book['version']) != (book_id, version)):
                raise ValueError('Book version is not ready or its identity changed')
            task = self._task(db, book['task_id'], with_events=False)
            self._validate_manifest(task, book['manifest'], self._upload(db, book['upload_id']))
            return book

    def public_record(self, record: dict) -> dict:
        """Whitelist UI data; original paths/events/errors stay in private storage."""
        kind = record.get('kind')
        if kind == 'book':
            if record.get('simulated') is not False:
                raise ValueError('Simulated versions are not a user-selectable library')
            keys = BOOK_PUBLIC
        elif kind == 'task':
            keys = TASK_PUBLIC
        elif kind == 'upload':
            keys = UPLOAD_PUBLIC
        else:
            raise ValueError('Unknown public record type')
        public = {key: record[key] for key in keys if key in record}
        if kind == 'task':
            code = public.get('error_code')
            if code:
                public['error_code'] = code if code in ERROR_MESSAGES else 'ingestion_failed'
                public['error_message'] = ERROR_MESSAGES[public['error_code']]
            else:
                public['error_message'] = None
        return public
