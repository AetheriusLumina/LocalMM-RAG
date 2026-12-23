"""Retained per-conversation documents, separate from the textbook registry.

Reuses the established ingestion and version verification. Browser IDs never
select an owner, source path or ready state. A document is not textbook truth.
"""
from contextlib import contextmanager
from copy import copy
import json
from pathlib import Path
import re
import sqlite3
import uuid

from .library_store import LibraryStore, MAX_UPLOAD_BYTES
from .library_runtime import LibraryRuntime

_ID = re.compile(r'[0-9a-f]{32}\Z')
MAX_DOCUMENTS = 3

def actor(value):
    if not isinstance(value, str) or str(uuid.UUID(value)) != value:
        raise ValueError('Expected canonical authenticated identity')
    return value

def validate_document_ids(value):
    if value is None: return []
    if (not isinstance(value, list) or len(value) > MAX_DOCUMENTS
            or any(not isinstance(v, str) or not _ID.fullmatch(v) for v in value)
            or len(set(value)) != len(value)):
        raise ValueError('Expected at most three unique temporary document IDs')
    return list(value)

class _ContextStore:
    """Expose exactly the registered versions bound to this owner/context."""
    def __init__(self, documents, record):
        self.documents, self.record = documents, record

    def selections(self):
        record=self.record
        rows=self.documents.bind(record['owner_id'],record['conversation_id'],record['document_ids'])
        keys=[(r['book_id'],r['version']) for r in record['textbook_versions']+rows]
        return [{'book_id':b,'version':v} for b,v in dict.fromkeys(keys)]

    def _temporary_book(self, key, document):
        try:
            book = self.documents.store.get_book_version(*key)
        except KeyError as error:
            raise ValueError('Selected temporary source version is missing') from error
        return {**book, 'title': document['filename'], 'source_scope': 'temporary_document',
                'temporary_document_id': document['id']}

    def get_book_version(self, book_id, version):
        # Source links can open one version without validating unrelated books.
        # Re-bind session ownership before looking up either backing store.
        service, record = self.documents, self.record
        key = (book_id, version)
        rows = service.bind(record['owner_id'], record['conversation_id'], record['document_ids'])
        temporary = next((r for r in rows if (r['book_id'], r['version']) == key), None)
        selected = any((r['book_id'], r['version']) == key for r in record['textbook_versions'])
        if temporary and selected:
            raise ValueError('Ambiguous context source version')
        if temporary:
            return self._temporary_book(key, temporary)
        if selected:
            return service.book_runtime.store.get_book_version(*key)
        raise KeyError('Source version outside the bound context')

    def list_books(self):
        service, record = self.documents, self.record
        rows = service.bind(record['owner_id'], record['conversation_id'], record['document_ids'])
        temporary = {}
        for row in rows:temporary.setdefault((row['book_id'],row['version']),row)
        main = {(r['book_id'], r['version']) for r in record['textbook_versions']}
        # Both stores recheck full version artifacts. Never substitute a newer
        # book, another conversation's temporary version, or an old index.
        result = []
        if main:
            for book in service.book_runtime.store.list_books():
                if (book['book_id'], book['version']) in main:
                    result.append(book)
        for key, document in temporary.items():
            result.append(self._temporary_book(key, document))
        keys = [(b['book_id'], b['version']) for b in result]
        if len(keys) != len(set(keys)) or set(keys) != main | set(temporary):
            raise ValueError('Context source version missing, changed or ambiguous')
        registered={ (b['book_id'],b['version']):b for b in result }
        order=dict.fromkeys([(r['book_id'],r['version']) for r in record['textbook_versions']]+list(temporary))
        return [registered[key] for key in order]

class TemporaryDocuments:
    def __init__(self, root, work_root, gpu_lock, *, options=None, book_runtime=None,
                 public_base_url='http://127.0.0.1/localmm/api/temporary-contexts'):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.max_upload_bytes=book_runtime.store.max_upload_bytes if book_runtime is not None else MAX_UPLOAD_BYTES
        self.store = LibraryStore(self.root / 'library', max_upload_bytes=self.max_upload_bytes,
            supported_extensions={'pdf', 'docx', 'md'})
        self.worker = LibraryRuntime(self.store, work_root, gpu_lock, **(options or {}))
        self.book_runtime = book_runtime
        self.public_base_url = public_base_url.rstrip('/')
        self.db = self.root / 'documents.sqlite3'
        self.views = {}
        with self._db() as connection:
            connection.execute('CREATE TABLE IF NOT EXISTS documents (id TEXT PRIMARY KEY,owner TEXT NOT NULL,conversation TEXT,task_id TEXT NOT NULL,filename TEXT NOT NULL)')
            connection.execute('CREATE TABLE IF NOT EXISTS contexts (id TEXT PRIMARY KEY,owner TEXT NOT NULL,record TEXT NOT NULL)')

    @contextmanager
    def _db(self):
        if self.root.resolve() != self.root: raise ValueError('Document root changed')
        connection = sqlite3.connect(self.db, timeout=10)
        try:
            with connection: yield connection
        finally: connection.close()

    def upload(self, owner, filename, content):
        owner = actor(owner)
        if not isinstance(filename, str) or Path(filename).suffix.lower() not in ('.pdf', '.docx', '.md'):
            raise ValueError('Only PDF/DOCX/Markdown temporary documents are supported')
        if Path(filename).suffix.lower() in ('.md', '.docx') and len(content) > 32 * 1024 * 1024:
            raise ValueError('Native temporary document exceeds existing 32MiB limit')
        upload = self.store.save_upload(filename, content)
        # A ready response must never reveal another owner's identical upload.
        task = self.store.create_task(upload['upload_id'], filename[:200], library_id=owner, tier='auto')
        identifier = uuid.uuid4().hex
        with self._db() as connection:
            connection.execute('INSERT INTO documents VALUES (?,?,NULL,?,?)',
                (identifier, owner, task['task_id'], filename))
        if task['stage'] == 'queued': self.worker.enqueue(task['task_id'])
        return self.state(owner, identifier)

    def _row(self, connection, owner, identifier):
        actor(owner)
        if not isinstance(identifier, str) or not _ID.fullmatch(identifier):
            raise ValueError('Invalid temporary document identity')
        row = connection.execute('SELECT conversation,task_id,filename FROM documents WHERE id=? AND owner=?',
            (identifier, owner)).fetchone()
        if row is None: raise KeyError('Temporary document not available')
        return {'id': identifier, 'owner_id': owner, 'conversation_id': row[0], 'task_id': row[1], 'filename': row[2]}

    def state(self, owner, identifier):
        with self._db() as connection: row = self._row(connection, owner, identifier)
        task = self.store.public_record(self.store.get_task(row['task_id']))
        return {'id': identifier, 'filename': row['filename'], 'stage': task['stage'],
            'source_scope': 'temporary_document',
            **{k: task[k] for k in ('error_code', 'error_message') if task.get(k)}}

    def bind(self, owner, conversation, identities):
        owner, conversation = actor(owner), actor(conversation)
        identities = validate_document_ids(identities)
        with self._db() as connection:
            connection.execute('BEGIN IMMEDIATE')
            rows = [self._row(connection, owner, identifier) for identifier in identities]
            for row in rows:
                if row['conversation_id'] not in (None, conversation):
                    raise ValueError('Temporary document belongs to another conversation')
                task = self.store.get_task(row['task_id'])
                if task['stage'] != 'ready' or not task.get('book_id') or not task.get('version'):
                    raise ValueError('Temporary document is not ready')
                row.update(book_id=task['book_id'], version=task['version'], conversation_id=conversation)
            # Commit only after every ID, owner, session and ready state passed.
            for row in rows:
                connection.execute('UPDATE documents SET conversation=? WHERE id=? AND owner=?',
                    (conversation, row['id'], owner))
        return rows

    def create_context(self, owner, conversation, identities, textbook_versions):
        if self.book_runtime is None: raise ValueError('Document source view is not configured')
        from .library_selection import parse_book_selections
        main = parse_book_selections(textbook_versions)
        rows = self.bind(owner, conversation, identities)
        if not rows: raise ValueError('A temporary context requires a document')
        record = {'owner_id': actor(owner), 'conversation_id': actor(conversation),
            'document_ids': validate_document_ids(identities), 'textbook_versions': main}
        serialized=json.dumps(record,ensure_ascii=False)
        with self._db() as connection:
            connection.execute('BEGIN IMMEDIATE')
            previous=connection.execute('SELECT id FROM contexts WHERE owner=? AND record=? ORDER BY rowid LIMIT 1',
                (owner,serialized)).fetchone()
            identifier=previous[0] if previous else uuid.uuid4().hex
            if previous is None:
                connection.execute('INSERT INTO contexts VALUES (?,?,?)',(identifier,owner,serialized))
        return identifier, self.context_runtime(owner, identifier)

    def context_runtime(self, owner, identifier):
        actor(owner)
        if not isinstance(identifier, str) or not _ID.fullmatch(identifier): raise ValueError('Invalid context ID')
        with self._db() as connection:
            row = connection.execute('SELECT record FROM contexts WHERE id=? AND owner=?', (identifier, owner)).fetchone()
        if row is None: raise KeyError('Temporary context not available')
        record = json.loads(row[0])
        if record['owner_id'] != owner: raise ValueError('Context owner changed')
        from .book_runtime import BookRuntime
        if identifier not in self.views:
            legacy = copy(self.book_runtime.legacy_engine)
            # BookRuntime's legacy asset shortcut is useful for old public
            # book links, but a private context may serve only selected sources.
            legacy.assets = {};legacy.asset_by_path = {}
            runtime = BookRuntime(legacy, _ContextStore(self, record),
                asset_base_url=self.public_base_url + '/' + identifier,
                index_factory=self.book_runtime.index_factory)
            runtime._query_caches = self.book_runtime._query_caches
            self.views[identifier] = runtime
        return self.views[identifier]

    def resolve_context(self, owner, identifier):
        runtime = self.context_runtime(owner, identifier)
        # Always explicit: [] must never expand into all temporary documents.
        # resolve() itself verifies the complete registered versions. Building
        # the ID list must not repeat that expensive full-source verification.
        engine = runtime.resolve(runtime.store.selections())
        engine.runtime_identity['temporary_documents'] = {'enabled': True, 'context_id': identifier,
            'scope': 'current_documents_and_selected_textbooks', 'textbook_truth': False}
        return engine
