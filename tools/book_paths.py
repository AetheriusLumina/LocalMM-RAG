"""Small filesystem guards shared by legacy book entry points; no I/O writes."""
from pathlib import Path, PureWindowsPath
import re


BOOK_ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]*$')
WINDOWS_DEVICES = {'CON', 'PRN', 'AUX', 'NUL'} | {
    prefix + str(number) for prefix in ('COM', 'LPT') for number in range(1, 10)
}


def contained_path(root, relative):
    """Resolve before use: a relative path or existing link must stay in root."""
    root = Path(root).resolve()
    if not isinstance(relative, str) or not relative:
        raise ValueError('Book path must be a nonempty relative path')
    relative = relative.replace('\\', '/')
    if Path(relative).is_absolute() or PureWindowsPath(relative).drive or '..' in relative.split('/'):
        raise ValueError('Book path must not be absolute or contain parent traversal')
    target = (root / relative).resolve()
    if target == root or not target.is_relative_to(root):
        raise ValueError('Book path resolves outside its declared root')
    return target


def staging_book_root(workspace, book_id):
    """Keep the existing slug format, rejecting Windows aliases and link escapes."""
    if (not isinstance(book_id, str) or not BOOK_ID_RE.fullmatch(book_id)
            or book_id.endswith('.') or book_id.split('.', 1)[0].upper() in WINDOWS_DEVICES):
        raise ValueError('book-id must start with a letter/number and use portable letters, numbers, dot, underscore or hyphen')
    staging = contained_path(workspace, 'staging/books')
    return contained_path(staging, book_id)
