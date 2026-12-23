"""Single-user library. Only the paired server may issue one-time chat grants."""
import hashlib
import hmac
import json
import re
import threading
import time
import uuid
from pathlib import Path


class OperatorAccess:
    def __init__(self, owner, key):
        if not isinstance(owner,str) or str(uuid.UUID(owner)) != owner:
            raise ValueError('Expected a canonical Dify account ID')
        if not isinstance(key,str) or not re.fullmatch('[0-9a-f]{64}',key):
            raise ValueError('Invalid private pairing key')
        self.owner=owner
        self._key=key
        self._pending={}
        self._lock=threading.Lock()

    @classmethod
    def load(cls, root):
        path=Path(root).resolve()/'operator.json'
        if path.resolve()!=path or not path.is_file():
            raise ValueError('Pair this private data directory with the Web service first (operator.json).')
        raw=json.loads(path.read_text(encoding='utf-8-sig'))
        return cls(raw['owner'],raw['key'])

    def allows(self, headers):
        supplied=headers.get('X-LocalMM-Service','')
        return (isinstance(supplied,str) and supplied.isascii() and hmac.compare_digest(supplied,self._key)
                and headers.get('X-LocalMM-Actor')==self.owner)

    def admit(self, control):
        if not control:
            raise ValueError('Missing request control')
        now=time.monotonic()
        with self._lock:
            self._pending={k:v for k,v in self._pending.items() if v[0]>now}
            if len(self._pending)>=128 or control['request_id'] in self._pending:
                raise ValueError('Cannot admit request')
            self._pending[control['request_id']]=(now+120,hashlib.sha256(control['cancel_token'].encode('ascii')).digest())

    def consume(self, context, control):
        if not control or not context or context.get('owner_id')!=self.owner:
            return False
        rid=control['request_id']
        with self._lock:
            item=self._pending.get(rid)
            if (item is None or item[0]<=time.monotonic() or
                    not hmac.compare_digest(item[1],hashlib.sha256(control['cancel_token'].encode('ascii')).digest())):
                return False
            del self._pending[rid]
            return True
