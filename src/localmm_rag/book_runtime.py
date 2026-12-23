"""Resolve verified book versions without loading another generation model.

Only store-registered artifacts establish a source. Candidate scores retain
their per-book scales; the existing shared reranker alone orders their union.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re

from .engine import RagEngine
from .evidence import checked_asset_bytes
from .indexing import sha256_file
from .library_store import _contained, _slug
from .library_scope import default_search_scope
from .retrieval import RetrievalIndex


LEXICAL_POLICY = 'global 3 lexical slots, selected-book round-robin; per-book Top50 retained; no score addition or RRF'


class CompositeIndex:
    """Namespace chunks and keep every book's original Top50 route and score."""
    def __init__(self, members):
        self.members = list(members)
        self.chunks = {}
        self.manifest = {'books': []}
        for profile, index in self.members:
            ref = profile['book_ref']
            self.manifest['books'].append({'book_id': profile['book_id'], 'version': profile['version'],
                'source_sha256': profile['source_sha256'], 'corpus_sha256': index.source_sha,
                'dense_manifest': index.manifest, 'artifacts': profile['manifest']['artifacts']})
            for original_id, chunk in index.chunks.items():
                if chunk.get('book_id') != profile['book_id'] or chunk.get('chunk_id') != original_id:
                    raise ValueError('Selected index/chunk book identity differs')
                cid = ref + '::' + original_id
                if cid in self.chunks: raise ValueError('Duplicate selected source identity')
                self.chunks[cid] = {**chunk, 'chunk_id': cid, 'original_chunk_id': original_id,
                    'book_id': profile['book_id'], 'version': profile['version'], 'book_ref': ref,
                    'source_sha256': profile['source_sha256'], 'book_title': profile['title']}
                if profile.get('locator_kind') in ('rendered_pdf_page','rendered_pdf_candidates'):
                    self.chunks[cid].update(source_kind=profile['source_kind'],locator_kind=profile['locator_kind'],source_pdf_sha256=profile['pdf_sha256'])
                self.chunks[cid].update({key:profile[key] for key in
                    ('source_scope','temporary_document_id') if key in profile})
        self.source_sha = hashlib.sha256(json.dumps(self.manifest, sort_keys=True).encode()).hexdigest()

    def search(self, query, limit=50, deadline=None):
        routes = {'dense': [], 'bm25': []}
        for profile, index in self.members:
            local = index.search(query, limit=limit, deadline=deadline)
            for route in routes:
                for rank, row in enumerate(local[route], 1):
                    cid = profile['book_ref'] + '::' + row['chunk_id']
                    if cid not in self.chunks: raise ValueError('Search refers to an unknown selected chunk')
                    routes[route].append({**row, 'chunk_id': cid, 'original_chunk_id': row['chunk_id'],
                        'book_id': profile['book_id'], 'version': profile['version'],
                        'book_ref': profile['book_ref'], 'source_sha256': profile['source_sha256'], 'book_rank': rank})
        return routes

    def lexical_direct(self, rows, limit=3):
        # A global finite budget prevents selected books multiplying E context.
        queues = [[r['chunk_id'] for r in rows if r['book_ref'] == profile['book_ref']]
                  for profile, _ in self.members]
        result = []
        for depth in range(max(map(len, queues), default=0)):
            for queue in queues:
                if depth < len(queue): result.append(queue[depth])
                if len(result) == limit: return result
        return result


class BookRuntime:
    def __init__(self, legacy_engine, store, *, asset_base_url=None, index_factory=RetrievalIndex):
        self.legacy_engine, self.store = legacy_engine, store
        self.asset_base_url = asset_base_url
        self.index_factory = index_factory
        self._engines = {}
        self._query_caches = {}
        self._page_cache_path = Path(legacy_engine.work_root) / 'workspace/data/rag/pages'
        self._page_cache_root = self._page_cache_path.resolve()

    def _books(self):
        # This public store operation rechecks source, corpus, indexes and assets.
        return {(b['book_id'], b['version']): b for b in self.store.list_books()
                if b.get('status') == 'ready' and b.get('simulated') is False}

    def _profile(self, book):
        native=book.get('source_kind')=='csv' and book.get('locator_kind')=='rendered_pdf_page'
        native_document=book.get('source_kind') in ('docx','md') and book.get('locator_kind')=='rendered_pdf_candidates'
        derived=native or native_document
        if not derived and (book.get('source_kind') != 'pdf' or book.get('locator_kind') != 'pdf_page'):
            raise ValueError('Selected format has no verified PDF source adapter')
        root = Path(book['book_root']).resolve()
        artifacts = book['manifest']['artifacts']
        paths = {name: _contained(root, item['path']) for name, item in artifacts.items()}
        source = paths['source']
        if source.suffix.lower() != ('.'+book['source_kind'] if derived else '.pdf') or sha256_file(source) != book['source_sha256']:
            raise ValueError('Selected original identity differs')
        original=source;pdf_sha=book['source_sha256']
        if derived:
            source=paths['rendered_pdf'];pdf_sha=book['manifest']['source_pdf_sha256']
            if source.suffix.lower()!='.pdf' or sha256_file(source)!=pdf_sha:raise ValueError('Selected rendered PDF identity differs')
        if paths['corpus'].name != 'chunks.jsonl': raise ValueError('Unsupported corpus artifact layout')
        return {'book_id': book['book_id'], 'version': book['version'],
            'book_ref': book['book_id'] + '@' + book['version'], 'title': book['title'],
            'book_root':root,'source_path':source,'source_sha256':book['source_sha256'],
            'original_source_path':original,'pdf_sha256':pdf_sha,'source_kind':book['source_kind'],'locator_kind':book['locator_kind'],
            'corpus_dir': paths['corpus'].parent, 'corpus_sha256': artifacts['corpus']['sha256'],
            'assets_root': _contained(root, book['manifest']['assets_root']) if book['manifest'].get('assets_root') else None,
            'annotations_path': paths.get('annotations'), 'manifest': book['manifest'],
            **{key:book[key] for key in ('source_scope','temporary_document_id') if key in book}}

    def resolve(self, selections):
        if not isinstance(selections, list): raise ValueError('Book selections must be an array')
        # No book knowledge is required from the user: unspecified means the
        # verified enabled library, never the old hardcoded single-book index.
        default_scope = not selections
        excluded = set()
        if default_scope:
            books = self._books()
            active, excluded = default_search_scope(books.values(), getattr(self.store, 'root', None))
            selections = [{'book_id': b['book_id'], 'version': b['version']} for b in active]
        keys = []
        for selection in selections:
            if not isinstance(selection, dict) or set(selection) != {'book_id', 'version'}:
                raise ValueError('Selection requires only book_id and version')
            key = (_slug(selection['book_id']), _slug(selection['version']))
            if key in keys: raise ValueError('Duplicate selected book version')
            keys.append(key)
        if not default_scope:
            # Each selected version still goes through full artifact verification,
            # including when its engine is warm. Do not touch unrelated originals.
            lookup = getattr(self.store, 'get_book_version', None)
            if callable(lookup):
                books = {}
                for key in keys:
                    book = lookup(*key)
                    if ((book.get('book_id'), book.get('version')) != key
                            or book.get('status') != 'ready' or book.get('simulated') is not False):
                        raise KeyError('Selected version unavailable')
                    books[key] = book
            else:
                books = self._books()
        profiles = [self._profile(books[key]) for key in keys]
        cache_key = tuple((p['book_ref'], p['source_sha256'], p['corpus_sha256']) for p in profiles)
        if cache_key not in self._engines:
            members = []
            for profile in profiles:
                index = self.index_factory(profile['corpus_dir'], embedding_api=self.legacy_engine.index.api)
                if index.source_sha != profile['corpus_sha256']:
                    raise ValueError('Loaded corpus differs from registered version')
                # Share only identical embedding model/options caches. This is
                # query reuse, never a substitute for model identity validation.
                signature = json.dumps({key: index.manifest[key] for key in
                    ('model', 'model_digest', 'embedding_options')}, sort_keys=True)
                index.query_cache = self._query_caches.setdefault(signature, {})
                members.append((profile, index))
            self._engines[cache_key] = RagEngine.for_books(self.legacy_engine, profiles, CompositeIndex(members))
        engine = self._engines[cache_key]
        # The existing empty-library guard returns a system message without
        # using either an old private textbook or a model when nothing is ready.
        engine.library_only = True
        engine.runtime_identity['search_scope'] = {
            'mode': 'all_enabled' if default_scope else 'explicit',
            'selected_book_refs': [p['book_ref'] for p in profiles],
            'excluded_default_versions': [dict(book_id=k[0], version=k[1]) for k in sorted(excluded)],
        }
        engine.asset_base_url = self.asset_base_url or getattr(self.legacy_engine, 'asset_base_url', 'http://127.0.0.1:8767')
        return engine

    def source_pdf(self, book_id, version):
        profile = self._profile(self.store.get_book_version(_slug(book_id), _slug(version)))
        return profile['source_path'],profile['pdf_sha256']

    def source_original(self,book_id,version):
        profile=self._profile(self.store.get_book_version(_slug(book_id), _slug(version)))
        return profile['original_source_path'],profile['source_sha256'],profile['source_kind']

    def asset(self, sha):
        if not isinstance(sha, str) or not re.fullmatch(r'[0-9a-f]{64}', sha): return None
        if sha in self.legacy_engine.assets:
            path = self.legacy_engine.assets[sha]
            checked_asset_bytes(path, sha)
            return path
        for engine in self._engines.values():
            if sha in engine.assets:
                books = self._books()
                for profile in engine.book_profiles.values():
                    if (profile['book_id'], profile['version']) not in books: raise ValueError('Asset book version is no longer ready')
                path = engine.assets[sha]
                checked_asset_bytes(path, sha)
                return path
        # An old message survives a server restart even before a book is
        # selected again. Only ready-version manifests and that source's known
        # page-cache folder are eligible; the client never supplies a path.
        for book in self._books().values():
            profile = self._profile(book)
            declaration = profile['manifest']['artifacts'].get('assets_manifest')
            if declaration and profile['assets_root']:
                manifest_path = _contained(profile['book_root'], declaration['path'])
                manifest = json.loads(checked_asset_bytes(manifest_path, declaration['sha256']).decode('utf-8-sig'))
                if (manifest.get('schema_version') != 'localmm-rag.assets.v1'
                        or _contained(profile['book_root'], manifest.get('assets_root')) != profile['assets_root']):
                    raise ValueError('Persisted asset root differs from ready version')
                for item in manifest['assets']:
                    if item.get('sha256') != sha: continue
                    path = _contained(profile['assets_root'], item['path'])
                    if path.suffix.lower() not in ('.png', '.jpg', '.jpeg', '.webp'): return None
                    if len(checked_asset_bytes(path, sha)) != item['bytes']:
                        raise ValueError('Persisted asset size differs')
                    return path
            path = self._page_asset(profile, sha)
            if path is not None: return path
        return None

    def _page_asset(self, profile, sha):
        if self._page_cache_path.resolve() != self._page_cache_root:
            raise ValueError('Rendered-page cache root changed')
        pdf_sha=profile.get('pdf_sha256',profile['source_sha256'])
        folder = _contained(self._page_cache_root,pdf_sha[:16])
        if not folder.is_dir(): return None
        for candidate in sorted(folder.glob('pdf_*.json')):
            # Resolve both metadata and image through the fixed cache root.
            # No recursive scan, path field or filename from a web request.
            metadata_path = _contained(self._page_cache_root, candidate.relative_to(self._page_cache_root).as_posix())
            try:
                metadata = json.loads(metadata_path.read_text(encoding='utf-8'))
            except (ValueError, UnicodeError):
                continue  # Incomplete unrelated cache is retained, never served.
            if not isinstance(metadata, dict) or metadata.get('sha256') != sha: continue
            page = metadata.get('pdf_page')
            if (metadata.get('source_pdf_sha256') != pdf_sha
                    or type(page) is not int or not 1 <= page <= 10000
                    or candidate.name != f'pdf_{page:04d}.json' or metadata.get('scale_to') != 2400):
                raise ValueError('Persisted page/source identity differs')
            path = _contained(self._page_cache_root, candidate.with_suffix('.png').relative_to(self._page_cache_root).as_posix())
            checked_asset_bytes(path, sha)
            return path
        return None
