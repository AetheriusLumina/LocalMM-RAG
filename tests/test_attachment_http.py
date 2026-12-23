"""Actual upload/chat handlers bind opaque image IDs to verified originals."""
from io import BytesIO
import json
from pathlib import Path
import tempfile
import sys
from threading import Lock
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from localmm_rag import server
from localmm_rag.attachments import AttachmentStore,MAX_IMAGE_BYTES

def picture():
    stream=BytesIO();Image.new('RGB',(12,9),'blue').save(stream,format='PNG');return stream.getvalue()

class AttachmentHTTPTests(unittest.TestCase):
    def make(self,root,path,body,media='application/json',**headers):
        self.received=[]
        engine=SimpleNamespace(chat=lambda query,**options:self.received.append(options) or {'answer':'ok'})
        store=AttachmentStore(Path(root));self.store=store
        cls=server.make_handler(engine,Lock(),SimpleNamespace(resolve=lambda value:value),attachment_store=store)
        handler=object.__new__(cls);handler.path=path
        handler.headers={'Content-Length':str(len(body)),'Content-Type':media,**headers}
        handler.rfile=BytesIO(body);handler.wfile=BytesIO();handler.json_response=Mock();handler.log_error=Mock()
        return handler

    def test_upload_then_chat_receives_the_same_image_bytes_without_client_paths(self):
        with tempfile.TemporaryDirectory() as root:
            handler=self.make(root,'/chat-attachments?filename=weather.png',picture(),'image/png');handler.do_POST()
            code,item=handler.json_response.call_args.args;self.assertEqual(code,201)
            payload={'query':'解释这张图','allow_codex':False,'attachment_ids':[item['attachment']['id']]}
            handler=self.make(root,'/chat',json.dumps(payload).encode());handler.do_POST()
            self.assertEqual(handler.json_response.call_args.args[0],200)
            self.assertEqual(len(self.received[0]['attachments']),1)
            self.assertEqual(Path(self.received[0]['attachments'][0]['path']).read_bytes(),picture())

    def test_bad_id_changed_image_and_cross_origin_upload_never_start_model(self):
        with tempfile.TemporaryDirectory() as root:
            handler=self.make(root,'/chat',b'{"query":"x","attachment_ids":["../private"]}');handler.do_POST()
            self.assertEqual(handler.json_response.call_args.args[0],400);self.assertEqual(self.received,[])
            handler=self.make(root,'/chat-attachments?filename=a.png',picture(),'image/png',Origin='http://foreign');handler.do_POST()
            self.assertEqual(handler.json_response.call_args.args[0],403)
            item=self.store.upload(picture(),'a.png','image/png');Path(self.store.resolve([item['id']])[0]['path']).write_bytes(b'changed')
            handler=self.make(root,'/chat',json.dumps({'query':'x','allow_codex':False,'attachment_ids':[item['id']]}).encode());handler.do_POST()
            self.assertEqual(handler.json_response.call_args.args[0],409);self.assertEqual(self.received,[])

    def test_size_rejected_before_reading_and_old_five_value_adapter_kept(self):
        with tempfile.TemporaryDirectory() as root:
            handler=self.make(root,'/chat-attachments?filename=a.png',b'x','image/png',**{'Content-Length':str(MAX_IMAGE_BYTES+1)})
            handler.rfile=Mock();handler.do_POST();handler.rfile.read.assert_not_called()
            self.assertEqual(handler.json_response.call_args.args[0],413)
            body=b'{"query":"x","attachment_ids":["aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"]}'
            self.assertEqual(len(server.parse_chat_payload(body)),5)
            self.assertEqual(server.parse_chat_envelope(body)[5],['a'*32])

    def test_text_only_selected_model_never_receives_images(self):
        with tempfile.TemporaryDirectory() as root:
            handler=self.make(root,'/chat-attachments?filename=a.png',picture(),'image/png');handler.do_POST()
            item=handler.json_response.call_args.args[1]['attachment']
            engine=SimpleNamespace(chat=Mock())
            catalog=SimpleNamespace(resolve=lambda value:value,get=lambda:{'data':[
                {'model':'text-only','inputModalities':['text']}],
                'defaults':{'model':'text-only','reasoning_effort':'medium'}})
            cls=server.make_handler(engine,Lock(),catalog,attachment_store=self.store)
            handler=object.__new__(cls);handler.path='/chat'
            body=json.dumps({'query':'解释图片','attachment_ids':[item['id']],
                'codex':{'model':'text-only','reasoning_effort':'medium'}}).encode()
            handler.headers={'Content-Length':str(len(body)),'Content-Type':'application/json'}
            handler.rfile=BytesIO(body);handler.json_response=Mock()
            handler.do_POST()
            self.assertEqual(handler.json_response.call_args.args[0],400)
            engine.chat.assert_not_called()

if __name__=='__main__':unittest.main()
