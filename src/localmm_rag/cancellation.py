"""Request-scoped cooperative cancellation; no shared model/process is killed.

The capability is transport control, never evidence or a model instruction.
An acknowledgement requests cancellation; only worker exit releases GPU work.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
import hashlib
import hmac
import re
import threading
import time
from .request_progress import RequestProgress

_current = ContextVar('localmm_request_cancellation', default=None)


class RequestCancelled(BaseException):
    """Bypass ordinary retry, synthesis fallback and degraded answer handlers."""


def parse_cancel_control(value):
    if value is None:
        return None
    if (not isinstance(value, dict) or set(value) != {'request_id', 'cancel_token'}
            or not isinstance(value['request_id'], str)
            or re.fullmatch('[0-9a-f]{32}', value['request_id']) is None
            or not isinstance(value['cancel_token'], str)
            or re.fullmatch('[0-9a-f]{64}', value['cancel_token']) is None):
        raise ValueError('Invalid request cancellation capability')
    return dict(value)


class _Token:
    def __init__(self, control, now):
        self.request_id = control['request_id']
        self.secret_hash = hashlib.sha256(control['cancel_token'].encode('ascii')).digest()
        self.event = threading.Event()
        self.started = False
        self.terminal = None
        self.updated_at = now
        self.audits = []
        self.runtime_exit_uncertain = False
        self.progress = None

    def verify(self, control):
        candidate = hashlib.sha256(control['cancel_token'].encode('ascii')).digest()
        if not hmac.compare_digest(candidate, self.secret_hash):
            raise PermissionError('Unknown cancellation capability')


class CancelRegistry:
    """Bounded in-memory capability registry including pre-start tombstones.

    Active requests never expire. Completed/pre-start entries expire after TTL;
    capacity exhaustion rejects new control IDs without evicting active work.
    """
    def __init__(self, capacity=1024, ttl=600, clock=time.monotonic,serial_ollama=False):
        if type(capacity) is not int or capacity < 1 or ttl < 600:
            raise ValueError('Invalid cancellation retention limits')
        self.capacity, self.ttl, self.clock = capacity, ttl, clock
        self._entries = {}
        self._lock = threading.Lock()
        if type(serial_ollama) is not bool:raise ValueError('Expected explicit serial provider flag')
        self.serial_ollama=serial_ollama

    def _entry(self, control):
        control = parse_cancel_control(control)
        if control is None:
            raise ValueError('Cancellation capability required')
        now = self.clock()
        expired = [key for key, token in self._entries.items()
                   if (not token.started or token.terminal is not None)
                   and now-token.updated_at >= self.ttl]
        for key in expired:
            del self._entries[key]
        token = self._entries.get(control['request_id'])
        if token is None:
            if len(self._entries) >= self.capacity:
                raise OverflowError('Cancellation registry is full')
            token = _Token(control, now)
            token.serial_ollama=self.serial_ollama
            self._entries[token.request_id] = token
        else:
            token.verify(control)
        return token

    def start(self, control):
        with self._lock:
            token = self._entry(control)
            if token.started:
                raise ValueError('Request control ID already used')
            token.started = True
            token.progress = RequestProgress(self.clock)
            token.progress.update('preparing')
            token.updated_at = self.clock()
            return token

    def cancel(self, control):
        with self._lock:
            token = self._entry(control)
            if token.terminal is not None:
                return token.terminal
            token.event.set()
            if token.progress is not None:token.progress.close()
            token.updated_at = self.clock()
            return 'cancel_requested'

    def finish(self, token):
        if token is None:
            return
        with self._lock:
            if self._entries.get(token.request_id) is not token:
                raise ValueError('Unknown request token')
            if token.terminal is None:
                token.terminal = 'cancelled' if token.event.is_set() else 'completed'
            if token.progress is not None:token.progress.close()
            token.updated_at = self.clock()

    def complete(self, token):
        """Atomically commit worker completion before sending its final body.

        A cancel after this point cannot withdraw a completed response. A
        pending cancellation instead wins and must not deliver the old answer.
        """
        if token is None:
            return
        with self._lock:
            if self._entries.get(token.request_id) is not token:
                raise ValueError('Unknown request token')
            if token.event.is_set():
                raise RequestCancelled('Request cancelled before completion')
            token.terminal = 'completed'
            if token.progress is not None:token.progress.close()
            token.updated_at = self.clock()

    def read_progress(self,control):
        control=parse_cancel_control(control)
        if control is None:raise ValueError('Progress capability required')
        with self._lock:
            now=self.clock()
            for key in [key for key,t in self._entries.items() if (not t.started or t.terminal is not None) and now-t.updated_at>=self.ttl]:
                del self._entries[key]
            token=self._entries.get(control['request_id'])
            if token is None:return {'state':'waiting','revision':0,'stage':'waiting','elapsed_seconds':0,'partial_draft':None}
            token.verify(control)
            state=token.terminal or ('cancel_requested' if token.event.is_set() else ('running' if token.started else 'waiting'))
            if token.progress is None:return {'state':state,'revision':0,'stage':'stopping' if token.event.is_set() else 'waiting','elapsed_seconds':0,'partial_draft':None}
            return token.progress.snapshot(state)


@contextmanager
def cancellation_scope(token):
    previous = _current.set(token)
    try:
        yield
    finally:
        _current.reset(previous)


def checkpoint():
    token = _current.get()
    if token is not None and token.event.is_set():
        error=RequestCancelled('Request cancelled by its control capability')
        error.completed_stage_audits=list(token.audits)
        raise error

def report_progress(stage,draft=None):
    token=_current.get()
    if token is None or token.progress is None:return False
    return token.progress.update(stage,draft)


def current_request_id():
    token = _current.get()
    return token.request_id if token is not None else None


def current_cancellation():
    """Transport adapters may observe only the current request's private token."""
    return _current.get()


def retain_completed(row):
    """Keep already-computed private values before the next cancel checkpoint."""
    token=_current.get()
    if token is not None:token.audits.append(deepcopy(row))


def completed_audits(token=None):
    token=token if token is not None else _current.get()
    return list(token.audits) if token is not None else []


def release_completed_audits(token=None):
    """Call only after its append-only private audit was successfully written."""
    token=token if token is not None else _current.get()
    if token is not None:token.audits.clear()
