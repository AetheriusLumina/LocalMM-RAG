"""Real loopback sockets: stop a request blocked before headers or in a body."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from localmm_rag.cancellation import CancelRegistry, RequestCancelled, cancellation_scope
from localmm_rag.indexing import api_json

CONTROL = {'request_id': 'd' * 32, 'cancel_token': 'e' * 64}


class HTTPInterruptTests(unittest.TestCase):
    def test_refused_connection_does_not_quarantine_no_request_was_sent(self):
        import socket
        with socket.socket() as reserved:
            reserved.bind(('127.0.0.1',0));port=reserved.getsockname()[1]
        registry=CancelRegistry();token=registry.start(CONTROL)
        with cancellation_scope(token),self.assertRaises(ConnectionRefusedError):
            api_json(f'http://127.0.0.1:{port}/api/chat',{'model':'synthetic'})
        self.assertFalse(token.runtime_exit_uncertain)

    def exercise(self, mode, cancel=True, serial=False, fail_fence=False):
        entered, disconnected, release = (threading.Event() for _ in range(3))
        provider_done=threading.Event()
        prefix = b'{"message":{"content":"already emitted'

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args): pass

            def do_POST(self):
                payload=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                if payload.get('options',{}).get('num_predict')==1:
                    provider_done.wait(3)
                    data=b'{"done":true,"eval_count":1}'
                    self.send_response(500 if fail_fence else 200);self.send_header('Content-Length',str(len(data)));self.end_headers()
                    self.wfile.write(data);return
                if mode == 'body':
                    self.send_response(200); self.send_header('Content-Length', '10000'); self.end_headers()
                    self.wfile.write(prefix); self.wfile.flush()
                elif mode in ('complete','error'):
                    data = b'{"done":true}'
                    self.send_response(500 if mode=='error' else 200); self.send_header('Content-Length', str(len(data))); self.end_headers()
                    self.wfile.write(data); self.wfile.flush(); entered.set(); return
                entered.set()
                # Independent evidence that the client connection actually closed.
                self.connection.settimeout(4)
                try:
                    if not self.connection.recv(1): disconnected.set()
                except (ConnectionError, OSError): disconnected.set()
                release.wait(.15 if serial else 5)  # EOF need not mean this provider has finished.
                provider_done.set()

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        server.daemon_threads = True
        serving = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .01})
        registry = CancelRegistry(); token = registry.start(CONTROL); result = []
        token.serial_ollama=serial

        def work():
            with cancellation_scope(token):
                try:
                    result.append(api_json(f'http://127.0.0.1:{server.server_port}/api/chat', {'model':'synthetic','stream': False},
                                           deadline=time.monotonic()+.15 if mode=='timeout' else None))
                except BaseException as error: result.append(error)

        worker = threading.Thread(target=work)
        serving.start(); worker.start()
        try:
            self.assertTrue(entered.wait(3), 'request never reached server')
            if mode == 'body': time.sleep(.08)  # Allow read1 to retain the emitted prefix.
            started = time.monotonic()
            if cancel: registry.cancel(CONTROL)
            worker.join(2)
            self.assertFalse(worker.is_alive(), 'cancelled HTTP is still blocking')
            if cancel:
                from localmm_rag.runtime_process import RuntimeExitUnconfirmed
                self.assertIsInstance(result[0], RequestCancelled if serial and not fail_fence else RuntimeExitUnconfirmed)
                self.assertTrue(disconnected.wait(1), 'client did not close its own socket')
                self.assertLess(time.monotonic() - started, 2)
                audit = next(row for row in token.audits if row['stage']=='http_interrupted')
                self.assertEqual(audit['stage'], 'http_interrupted')
                self.assertEqual(audit['payload'], {'model':'synthetic','stream': False})
                self.assertEqual(token.runtime_exit_uncertain,not serial or fail_fence)
                if mode == 'body':
                    import base64
                    self.assertEqual(base64.b64decode(audit['received_body_base64']), prefix)
                self.assertNotIn(CONTROL['cancel_token'], json.dumps(audit))
            elif mode=='timeout':
                from localmm_rag.runtime_process import RuntimeExitUnconfirmed
                self.assertIsInstance(result[0],RuntimeExitUnconfirmed)
                self.assertTrue(token.runtime_exit_uncertain)
                self.assertTrue(token.audits)
            elif mode=='error':
                from urllib.error import HTTPError
                self.assertIsInstance(result[0],HTTPError)
                self.assertEqual(json.loads(result[0].read()),{'done':True})
            else: self.assertEqual(result[0], {'done': True})
        finally:
            release.set(); registry.cancel(CONTROL)
            worker.join(5); server.shutdown(); server.server_close(); serving.join(2)

    def test_cancel_waiting_for_headers_closes_request_socket(self): self.exercise('headers')

    def test_cancel_mid_body_preserves_received_bytes(self): self.exercise('body')

    def test_controlled_success_keeps_json_contract(self): self.exercise('complete', cancel=False)

    def test_controlled_http_error_keeps_provider_body(self):self.exercise('error',cancel=False)

    def test_serial_provider_fence_confirms_slot_drained(self):self.exercise('headers',serial=True)

    def test_failed_cleanup_fence_requires_quarantine(self):self.exercise('headers',serial=True,fail_fence=True)

    def test_provider_timeout_without_exit_proof_bypasses_retry(self):self.exercise('timeout',cancel=False)


if __name__ == '__main__': unittest.main()
