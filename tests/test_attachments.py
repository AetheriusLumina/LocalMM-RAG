"""Private image attachments are verified originals, not user-controlled paths."""
import hashlib
from io import BytesIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))

def png():
    stream=BytesIO();Image.new('RGB',(12,9),'blue').save(stream,format='PNG');return stream.getvalue()

class AttachmentStoreTests(unittest.TestCase):
    def store(self,root):
        from localmm_rag.attachments import AttachmentStore
        return AttachmentStore(Path(root))

    def test_original_bytes_and_public_identity_survive_a_store_restart(self):
        with tempfile.TemporaryDirectory() as root:
            content=png();item=self.store(root).upload(content,'weather.png','image/png')
            self.assertEqual(item['sha256'],hashlib.sha256(content).hexdigest())
            self.assertEqual((item['width'],item['height']),(12,9))
            self.assertNotIn('path',item)
            assets=self.store(root).resolve([item['id']])
            self.assertEqual(Path(assets[0]['path']).read_bytes(),content)
            self.assertEqual(assets[0]['source_kind'],'user_upload')

    def test_rejects_disguised_truncated_and_animated_images(self):
        stream=BytesIO()
        Image.new('RGB',(12,9),'blue').save(stream,format='PNG',save_all=True,
            append_images=[Image.new('RGB',(12,9),'red')])
        with tempfile.TemporaryDirectory() as root:
            store=self.store(root)
            for content,name,media in ((b'<svg/>','a.png','image/png'),(png()[:30],'a.png','image/png'),
                                       (png(),'a.jpg','image/jpeg'),(stream.getvalue(),'a.png','image/png')):
                with self.subTest(name=name,size=len(content)),self.assertRaises(ValueError):store.upload(content,name,media)

    def test_rejects_paths_duplicate_or_too_many_ids(self):
        with tempfile.TemporaryDirectory() as root:
            store=self.store(root);ident=store.upload(png(),'weather.png','image/png')['id']
            for ids in (['../private'],['file:///a.png'],[ident,ident],[str(n)*32 for n in range(4)],'not-list'):
                with self.subTest(ids=ids),self.assertRaises(ValueError):store.resolve(ids)
            for name in ('../a.png','C:\\private.png','bad\n.png','a.svg'):
                with self.subTest(name=name),self.assertRaises(ValueError):store.upload(png(),name,'image/png')

    def test_changed_image_is_not_sent_as_the_registered_original(self):
        with tempfile.TemporaryDirectory() as root:
            store=self.store(root);item=store.upload(png(),'weather.png','image/png')
            path=Path(store.resolve([item['id']])[0]['path']);path.write_bytes(b'changed')
            with self.assertRaises(ValueError):store.resolve([item['id']])

    def test_byte_and_pixel_limits_are_checked_before_acceptance(self):
        from localmm_rag.attachments import MAX_IMAGE_BYTES
        with tempfile.TemporaryDirectory() as root:
            store=self.store(root)
            with self.assertRaises(ValueError):store.upload(b'x'*(MAX_IMAGE_BYTES+1),'a.png','image/png')
            # A header advertises an excessive decoded size; no huge allocation.
            import struct,zlib
            raw=bytearray(png());raw[16:24]=struct.pack('>II',10000,10000)
            raw[29:33]=struct.pack('>I',zlib.crc32(raw[12:29]))
            with self.assertRaises(ValueError):store.upload(bytes(raw),'a.png','image/png')

if __name__=='__main__':unittest.main()
