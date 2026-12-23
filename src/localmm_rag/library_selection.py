"""Validate selected identities; request input can never supply source paths."""
from .library_store import _slug


def parse_book_selections(value):
    # Empty means all enabled ready books when a library is configured. A
    # deployment without a library retains its standalone legacy route.
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError('Book selections must be an array')
    result, seen = [], set()
    for item in value:
        if not isinstance(item, dict) or set(item) != {'book_id', 'version'}:
            raise ValueError('Select only a registered book_id and version')
        key = (_slug(item['book_id']), _slug(item['version']))
        if key in seen:
            raise ValueError('Duplicate selected book version')
        seen.add(key)
        result.append({'book_id': key[0], 'version': key[1]})
    return result
