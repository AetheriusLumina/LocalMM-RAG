"""Rendered-page cache is bound to PDF, page and exact pixel bytes."""
from pathlib import Path
import sys
import tempfile
import hashlib
import json
import unittest
from unittest.mock import patch
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from localmm_rag.pages import rendered_page


class PageTests(unittest.TestCase):
    def test_cached_page_requires_matching_source_and_pixel_hashes(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as directory:
            root=Path(directory);pdf=root/'source.pdf';pdf.write_bytes(b'pdf fixture')
            source=hashlib.sha256(pdf.read_bytes()).hexdigest()
            folder=root/'cache'/source[:16];folder.mkdir(parents=True)
            image=folder/'pdf_0081.png';image.write_bytes(b'pixels')
            meta={'source_pdf_sha256':source,'pdf_page':81,'scale_to':2400,'sha256':hashlib.sha256(b'pixels').hexdigest()}
            image.with_suffix('.json').write_text(json.dumps(meta),encoding='utf-8')
            self.assertEqual(rendered_page(pdf,81,root/'cache',source), (image,meta))
            image.write_bytes(b'changed')
            with self.assertRaises(ValueError):rendered_page(pdf,81,root/'cache',source)

    def test_invalid_page_fails_before_spawning_renderer(self):
        with self.assertRaises(ValueError):rendered_page(Path('missing'),0,Path('cache'),'source')

    def test_pdf_changed_while_rendering_cannot_be_certified_with_the_old_hash(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as directory:
            root=Path(directory);pdf=root/'source.pdf';pdf.write_bytes(b'original')
            source=hashlib.sha256(b'original').hexdigest()
            def render(command,**kwargs):
                Path(command[-1]+'.png').write_bytes(b'new source pixels')
                pdf.write_bytes(b'changed during rendering')
                return SimpleNamespace(returncode=0,stderr='')
            with patch('localmm_rag.pages.shutil.which',return_value='renderer'),patch('localmm_rag.pages.subprocess.run',side_effect=render):
                with self.assertRaises(ValueError):rendered_page(pdf,81,root/'cache',source)
            self.assertFalse((root/'cache'/source[:16]/'pdf_0081.json').exists())
