"""Interrupt one owned loopback HTTP socket; never stop the shared model server."""
import base64
from http.client import HTTPConnection,IncompleteRead
import ipaddress
import io
import json
import socket
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit

from .cancellation import checkpoint, current_cancellation, retain_completed
from .runtime_process import RuntimeExitUnconfirmed


def _drain_serial_provider(url, payload):
    """One local inference fence, only when NUM_PARALLEL=1 is operator-verified.

    A tiny completed inference on the same model/options must acquire the old
    slot. It is cleanup work, never answer synthesis or an online model call.
    """
    path=urlsplit(url).path
    model=payload.get('model') if isinstance(payload,dict) else None
    if not isinstance(model,str) or not model:raise ValueError('Missing cleanup model identity')
    options=dict(payload.get('options') or {})
    fence={'model':model,'options':options}
    if 'keep_alive' in payload:fence['keep_alive']=payload['keep_alive']
    if path in ('/api/chat','/api/generate'):
        options['num_predict']=1
        fence.update(stream=False,think=False)
        if path=='/api/chat':fence['messages']=[{'role':'user','content':'0'}]
        else:fence['prompt']='0'
    elif path=='/api/embed':fence.update(input=['0'],truncate=False)
    elif path=='/api/embeddings':fence['prompt']='0'
    else:raise ValueError('Provider has no verified cleanup fence')
    # A cold model must finish loading before the probe acquires its slot.
    # Keep the original worker and GPU lock alive until an actual reply.
    result=loopback_json(url,fence,180,cleanup=True)
    retain_completed({'stage':'provider_drain_fence','url':url,'payload':fence,'response':result})
    if path in ('/api/chat','/api/generate'):
        valid=result.get('done') is True and type(result.get('eval_count')) is int and result['eval_count']>0
    else:
        vectors=result.get('embeddings') if path=='/api/embed' else [result.get('embedding')]
        valid=isinstance(vectors,list) and len(vectors)==1 and isinstance(vectors[0],list) and bool(vectors[0])
    if not valid:raise ValueError('Cleanup fence did not demonstrate inference completion')


class _Reader(io.RawIOBase):
    def __init__(self, owner):
        super().__init__(); self.owner=owner

    def readable(self): return True

    def readinto(self, buffer):
        while True:
            self.owner.check()
            try: return self.owner.socket.recv_into(buffer)
            except socket.timeout: continue


class _InterruptibleSocket:
    """Retry short OS waits below BufferedReader, preserving HTTP parser state.

    Cross-thread shutdown did not interrupt Windows reads reliably. Internal
    retries avoid Python's irreversible timed-out buffered-file state.
    """
    def __init__(self, sock, deadline, observe_cancel):
        self.socket=sock; self.deadline=deadline; self.observe_cancel=observe_cancel
        sock.settimeout(.05)

    def check(self):
        if self.observe_cancel: checkpoint()
        if time.monotonic()>=self.deadline: raise TimeoutError('Model HTTP budget exhausted')

    def sendall(self, data):
        view=memoryview(data)
        while view:
            self.check()
            try:
                sent=self.socket.send(view)
                if sent==0:raise ConnectionError('Model socket closed during send')
                view=view[sent:]
            except socket.timeout: continue

    def makefile(self, mode):
        if mode!='rb':raise ValueError('Expected HTTP response read stream')
        return io.BufferedReader(_Reader(self))

    def close(self):
        # HTTPConnection can release its reference after Connection:close
        # headers; the response reader still owns the socket until finally.
        pass


def loopback_json(url, payload, timeout, *, cleanup=False):
    """The same worker observes cancellation during header/body waits.

    This intentionally has no proxies or redirects: it is for the project's
    plain HTTP loopback Ollama endpoints, not a general online HTTP client.
    Bytes received before interruption remain in the private request audit.
    """
    parsed = urlsplit(url)
    host = parsed.hostname
    try: local = host == 'localhost' or ipaddress.ip_address(host).is_loopback
    except (ValueError, TypeError): local = False
    if parsed.scheme != 'http' or not local or parsed.username or parsed.password or parsed.fragment:
        raise ValueError('Controlled model HTTP requires a plain loopback URL')
    token = current_cancellation()
    if token is None: raise ValueError('Controlled HTTP requires a request scope')
    if not cleanup:checkpoint()
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode('utf-8')
    connection = HTTPConnection(host, parsed.port, timeout=min(timeout, 5))
    deadline = time.monotonic() + timeout
    parts, response, owned_socket = [], None, None
    status = None
    body_received=False
    request_started=False
    try:
        # Loopback connect is bounded independently. No reader thread is left
        # behind, and cancellation does not rely on cross-thread socket calls.
        connection.connect()
        owned_socket = connection.sock
        connection.sock=_InterruptibleSocket(owned_socket,deadline,not cleanup)
        target = parsed.path or '/'
        if parsed.query: target += '?' + parsed.query
        request_started=True
        connection.request('GET' if data is None else 'POST', target, body=data,
                           headers={'Content-Type': 'application/json'})
        # Without a verified serial slot, cancellation stops display first.
        # Drain the owned in-flight response before releasing the busy lock.
        # Never trust a disconnect to mean that a model has stopped.
        if (not cleanup and payload is not None and getattr(token,'drain_on_cancel',False)
                and not getattr(token,'serial_ollama',False)):
            connection.sock.observe_cancel=False
        response = connection.getresponse(); status = response.status
        while True:
            part = response.read1(65536)
            if not part: break
            parts.append(part)
        raw = b''.join(parts)
        if response.length not in (None,0):raise IncompleteRead(raw,response.length)
        body_received=True
        if not cleanup:checkpoint()
        if status >= 400:
            raise HTTPError(url, status, response.reason, response.headers, io.BytesIO(raw))
        return json.loads(raw)
    except BaseException as original_error:
        if not cleanup:
            token.runtime_exit_uncertain = payload is not None and request_started and not body_received
            # Close the cancelled connection BEFORE the fence so the provider
            # can observe disconnect and drain its old task.
            if response is not None:response.close()
            connection.close()
            if owned_socket is not None:
                try:owned_socket.shutdown(socket.SHUT_RDWR)
                except OSError:pass
                owned_socket.close()
            if token.runtime_exit_uncertain and getattr(token,'serial_ollama',False):
                try:
                    _drain_serial_provider(url,payload)
                    token.runtime_exit_uncertain=False
                except Exception as error:
                    retain_completed({'stage':'provider_drain_unconfirmed','error_type':type(error).__name__})
            retain_completed({'stage': 'http_interrupted', 'url': url, 'payload': payload,
                              'status': status, 'received_body_base64': base64.b64encode(b''.join(parts)).decode('ascii'),
                              'error_type':type(original_error).__name__,
                              'provider_exit_confirmed': not token.runtime_exit_uncertain})
            # Socket exit is confirmed here; upstream GPU completion is a
            # separate runtime acceptance question, never inferred from HTTP.
            if token.runtime_exit_uncertain:
                raise RuntimeExitUnconfirmed('Model provider exit unconfirmed; backend quarantined') from original_error
            checkpoint()
        raise
    finally:
        if response is not None: response.close()
        connection.close()
        if owned_socket is not None:
            try:owned_socket.shutdown(socket.SHUT_RDWR)
            except OSError:pass
            owned_socket.close()
