"""Server-to-server library dispatch; no threads, sockets or model calls.

The outer HTTP server validates Content-Length before reading bytes. All records
returned here pass through the store's public whitelist; disk paths and raw
exceptions never become response text. Runtime owns queue execution/recovery.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
from urllib.parse import parse_qs, urlsplit


MAX_JSON_BYTES = 32768
_ID = re.compile(r'^[0-9a-f]{32}$')
_SLUG = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,95}$')
_DEVICES = {'CON', 'PRN', 'AUX', 'NUL'} | {p + str(n) for p in ('COM', 'LPT') for n in range(1, 10)}
_MESSAGES = {
    'invalid_request': '请求参数不符合资料服务约定。',
    'invalid_origin': '请通过已登录的聊天页面访问资料服务。',
    'unsupported_media_type': '请求内容格式不受支持。',
    'unsupported_format': '此原件格式尚不在当前上传范围内。',
    'upload_too_large': '文件超过本项目允许的上传大小。',
    'request_too_large': '请求内容超过本项目允许的大小。',
    'not_found': '请求的资料或任务不存在。',
    'state_conflict': '任务状态或原件身份已变化，请刷新后重试。',
    'internal_error': '本地资料服务暂不可用，请稍后重试。',
}


class _RequestError(Exception):
    def __init__(self, status=400, code='invalid_request'):
        self.status, self.code = status, code


def _error(status, code):
    return status, {'error_code': code, 'error': _MESSAGES[code]}


def _ident(value):
    if not isinstance(value, str) or not _ID.fullmatch(value): raise _RequestError()
    return value


def _slug(value):
    if (not isinstance(value, str) or not _SLUG.fullmatch(value) or value.endswith('.')
            or value.split('.', 1)[0].upper() in _DEVICES):
        raise _RequestError()
    return value


def _target(value):
    # Encoded path segments are not aliases for task IDs or internal routes.
    if (not isinstance(value, str) or not value.startswith('/') or value.startswith('//')
            or any(ord(c) <= 32 or ord(c) == 127 for c in value)):
        raise _RequestError()
    try:
        parsed = urlsplit(value)
    except ValueError as error:
        raise _RequestError() from error
    if parsed.scheme or parsed.netloc or parsed.fragment or '%' in parsed.path or '\\' in parsed.path:
        raise _RequestError()
    return parsed.path, parsed.query


def _media_type(value):
    return value.split(';', 1)[0].strip().lower() if isinstance(value, str) else ''


def _json_object(body, content_type):
    if _media_type(content_type) != 'application/json': raise _RequestError(415, 'unsupported_media_type')
    if len(body) > MAX_JSON_BYTES: raise _RequestError(413, 'request_too_large')
    def pairs(values):
        result = {}
        for key, value in values:
            if key in result: raise ValueError('Duplicate JSON field')
            result[key] = value
        return result
    def nonfinite(value):
        raise ValueError('Nonfinite JSON constant')
    try:
        value = json.loads(body.decode('utf-8'), object_pairs_hook=pairs, parse_constant=nonfinite)
    except (UnicodeError, ValueError, RecursionError) as error:
        raise _RequestError() from error
    if not isinstance(value, dict): raise _RequestError()
    return value


def _filename(query):
    if re.search(r'%(?![0-9a-fA-F]{2})', query): raise _RequestError()
    try:
        values = parse_qs(query, keep_blank_values=True, strict_parsing=True,
            encoding='utf-8', errors='strict', max_num_fields=4)
    except (UnicodeError, ValueError) as error:
        raise _RequestError() from error
    if set(values) != {'filename'} or len(values['filename']) != 1: raise _RequestError()
    value = values['filename'][0]
    if (not value or len(value) > 255 or any(ord(c) < 32 or ord(c) == 127 for c in value)
            or any(c in value for c in '/\\:') or value[-1] in ' .'
            or value.split('.', 1)[0].upper() in _DEVICES):
        raise _RequestError()
    return value


class LibraryAPI:
    def __init__(self, runtime):
        self.runtime = runtime
        self.store = runtime.store

    def dispatch(self, method, path, body=b'', content_type='application/json', origin=None):
        """Return HTTP status and JSON payload; outer server owns HTTP framing."""
        try:
            if origin is not None: raise _RequestError(400, 'invalid_origin')
            if type(body) is not bytes or not isinstance(method, str): raise _RequestError()
            route, query = _target(path)
            if query and (route != '/library/uploads' or method != 'POST'): raise _RequestError()
            if method == 'GET' and body: raise _RequestError()
            return self._dispatch(method, route, query, body, content_type)
        except _RequestError as error:
            return _error(error.status, error.code)
        except KeyError:
            return _error(404, 'not_found')
        except (ValueError, OSError):
            # Inputs are checked before touching the store. A valid request can
            # still encounter a replaced original, unsafe path, or stale stage.
            return _error(409, 'state_conflict')
        except Exception:
            return _error(500, 'internal_error')

    def _task_response(self, task):
        public = self.store.public_record(task)
        if task.get('stage') == 'queued':
            self.runtime.enqueue(_ident(task.get('task_id')))
            return 202, {'task': public}
        # In particular, store-verified ready reuse never reruns inference.
        return 200, {'task': public}

    def _dispatch(self, method, route, query, body, content_type):
        if method == 'GET' and route == '/library':
            from .library_scope import default_search_scope
            ready = [book for book in self.store.list_books()
                if book.get('status') == 'ready' and book.get('simulated') is False]
            active, excluded = default_search_scope(ready, self.store.root)
            books = [{**book,
                'default_search_enabled': (book['book_id'], book['version']) not in excluded}
                for book in ready]
            from .library_visibility import visible_library_records
            books,tasks=visible_library_records(getattr(self.store,'root',None),books,self.store.list_tasks())
            books=[{**self.store.public_record(book),'default_search_enabled':book['default_search_enabled']} for book in books]
            tasks = [self.store.public_record(task) for task in tasks]
            return 200, {'books': books, 'tasks': tasks,
                'default_search': {'mode': 'all_enabled', 'book_count': len(active)}, 'limits': {
                'max_upload_bytes': self.store.max_upload_bytes,
                # Upload storage policy can be broader than ready-format support.
                'supported_extensions':sorted(set(self.store.supported_extensions)&set(getattr(self.runtime,'ready_extensions',('pdf',))))}}
        if method == 'POST' and route == '/library/uploads':
            if _media_type(content_type) != 'application/octet-stream': raise _RequestError(415, 'unsupported_media_type')
            if len(body) > self.store.max_upload_bytes: raise _RequestError(413, 'upload_too_large')
            filename = _filename(query)
            if Path(filename).suffix.lower().lstrip('.') not in self.store.supported_extensions:
                raise _RequestError(415, 'unsupported_format')
            if not body: raise _RequestError()
            return 201, {'upload': self.store.public_record(self.store.save_upload(filename, body))}
        if method == 'POST' and route == '/library/tasks':
            data = _json_object(body, content_type)
            if not {'upload_id', 'title'} <= set(data) or not set(data) <= {'upload_id', 'title', 'library_id', 'tier'}:
                raise _RequestError()
            upload_id = _ident(data['upload_id'])
            title = data['title']
            if (not isinstance(title, str) or not title.strip() or len(title) > 200
                    or any(ord(c) < 32 or ord(c) == 127 for c in title)):
                raise _RequestError()
            library_id = _slug(data.get('library_id', 'default'))
            tier = data.get('tier', 'auto')
            if tier not in ('auto', 'flash', 'basic', 'standard', 'advanced'): raise _RequestError()
            return self._task_response(self.store.create_task(upload_id, title, library_id=library_id, tier=tier))
        if route.startswith('/library/tasks/'):
            parts = route.split('/')
            if len(parts) == 4:
                task_id = _ident(parts[3])
                if method == 'GET': return 200, {'task': self.store.public_record(self.store.get_task(task_id))}
            elif len(parts) == 5 and parts[4] == 'retry':
                task_id = _ident(parts[3])
                if method == 'POST':
                    if _json_object(body, content_type) != {}: raise _RequestError()
                    return self._task_response(self.store.retry_task(task_id))
        # Source/asset responses and service limits belong to the outer server.
        return _error(404, 'not_found')
