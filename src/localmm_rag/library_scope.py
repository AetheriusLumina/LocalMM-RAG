"""Resolve a library's default scope without inferring intent from book titles.

All ready, non-simulated versions participate unless the library operator has
explicitly excluded their exact identity. Exclusion affects defaults only;
users may still select a registered excluded version for an engineering test.
"""
import json
from pathlib import Path

from .library_store import _contained, _slug


def default_search_scope(books, library_root=None):
    excluded = set()
    if library_root is not None:
        path = _contained(Path(library_root), 'default-search-scope.json')
        if path.exists():
            raw = path.read_bytes()
            if len(raw) > 32768:
                raise ValueError('Default search scope policy too large')
            def unique_pairs(pairs):
                result = {}
                for key, value in pairs:
                    if key in result: raise ValueError('Duplicate scope policy field')
                    result[key] = value
                return result
            policy = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=unique_pairs)
            if (not isinstance(policy, dict)
                    or set(policy) != {'schema_version', 'excluded_book_versions'}
                    or policy['schema_version'] != 'localmm-rag.default-search.v1'
                    or not isinstance(policy['excluded_book_versions'], list)):
                raise ValueError('Invalid default search scope policy')
            for row in policy['excluded_book_versions']:
                if (not isinstance(row, dict) or set(row) != {'book_id', 'version', 'reason'}
                        or not isinstance(row['reason'], str) or not row['reason'].strip()
                        or len(row['reason']) > 500):
                    raise ValueError('Exclusions require a version and an explicit reason')
                key = (_slug(row['book_id']), _slug(row['version']))
                if key in excluded: raise ValueError('Duplicate default scope exclusion')
                excluded.add(key)
    selected = sorted((b for b in books
        if b.get('status') == 'ready' and b.get('simulated') is False
        and (b['book_id'], b['version']) not in excluded),
        key=lambda b: (b['book_id'], b['version']))
    return selected, excluded
