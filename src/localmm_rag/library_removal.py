"""Remove exactly one confirmed version from a personal library.

The registry and a retryable local cleanup queue commit together. The caller
holds the same lock as chat/import. Retain independent notes and audit history.
"""
import json
import os
import re
import shutil
import stat
from pathlib import Path


def _directory(store, kind, identifier):
    if kind not in ('tasks', 'uploads') or not re.fullmatch('[a-f0-9]{32}', identifier):
        raise ValueError('Invalid private storage identity')
    root = store.root
    candidate = root / kind / identifier
    if candidate.resolve() != candidate or root.resolve() != root:
        raise ValueError('Redirected library path')
    return candidate


def _check_tree(root):
    # Windows junctions must not turn a task cleanup into an external removal.
    pending = [root]
    while pending:
        item = pending.pop()
        info = item.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
            raise ValueError('Refusing to follow a redirect')
        if stat.S_ISDIR(info.st_mode):
            pending.extend(item.iterdir())


def cleanup_removed(store):
    with store._db(write=True) as db:
        db.execute('CREATE TABLE IF NOT EXISTS removal_queue(kind TEXT, ident TEXT, PRIMARY KEY(kind,ident))')
        for kind, ident in db.execute('SELECT kind, ident FROM removal_queue').fetchall():
            try:
                folder = _directory(store, kind, ident)
                # Even a stale queue entry cannot delete a registered upload.
                sql = ('SELECT 1 FROM tasks WHERE task_id=?' if kind == 'tasks'
                       else 'SELECT 1 FROM uploads WHERE upload_id=?')
                if db.execute(sql, (ident,)).fetchone():
                    continue
                if os.name == 'nt':
                    folder = Path(chr(92)*2+'?'+chr(92)+str(folder))
                if folder.exists():
                    _check_tree(folder)
                    shutil.rmtree(folder)
                db.execute('DELETE FROM removal_queue WHERE kind=? AND ident=?', (kind, ident))
            except (OSError, ValueError):
                continue
        return db.execute('SELECT count(*) FROM removal_queue').fetchone()[0]


def remove_version(store, target):
    if not isinstance(target, dict) or set(target) != {'book_id', 'version', 'source_sha256'}:
        raise ValueError('Confirm exactly one source version')
    if not all(isinstance(x,str) for x in target.values()):
        raise ValueError('Invalid target')
    key = (target['book_id'], target['version'])
    with store._db(write=True) as db:
        row = db.execute('SELECT record FROM books WHERE book_id=? AND version=?', key).fetchone()
        if not row:
            raise KeyError('Book no longer present')
        book = json.loads(row[0])
        if book['simulated'] or book['source_sha256'] != target['source_sha256']:
            raise ValueError('Version or source changed')
        uid, tid = book['upload_id'], book['task_id']
        folder = _directory(store, 'tasks', tid)
        upload = _directory(store, 'uploads', uid)
        task = store._task(db, tid, with_events=False)
        if (task['stage'] != 'ready' or task['upload_id'] != uid
                or Path(book['book_root']).parent != folder
                or Path(store._upload(db,uid)['source_path']).parent != upload):
            raise ValueError('Storage ownership mismatch')
        db.execute('CREATE TABLE IF NOT EXISTS removal_queue(kind TEXT, ident TEXT, PRIMARY KEY(kind,ident))')
        db.execute('DELETE FROM books WHERE book_id=? AND version=?', key)
        if any(json.loads(other[0])['task_id']==tid for other in db.execute('SELECT record FROM books')):
            raise ValueError('Task is referenced by another version')
        db.execute('DELETE FROM events WHERE task_id=?', (tid,))
        db.execute('DELETE FROM tasks WHERE task_id=?', (tid,))
        db.execute('INSERT INTO removal_queue VALUES(?,?)', ('tasks',tid))
        if not any(json.loads(other[0])['upload_id']==uid for other in db.execute('SELECT record FROM tasks')):
            db.execute('DELETE FROM uploads WHERE upload_id=?', (uid,))
            db.execute('INSERT INTO removal_queue VALUES(?,?)', ('uploads',uid))
    return {'removed':True, 'cleanup_pending':bool(cleanup_removed(store))}
