"""Owned synthetic PDF/ZIP fixtures; fake only HTTP and PDF-counter boundaries."""
from __future__ import annotations

import copy
import importlib.util
import io
import json
import os
from pathlib import Path
import stat
import struct
import sys
import unittest
from unittest.mock import patch
import uuid
import zipfile
import zlib

BACKEND = Path(__file__).resolve().parents[1]
# The same assertions run in both workspace/apps/rag_backend and the exported
# src/tests/tools checkout. Never resolve an exported test into a user's home.
EXPORTED_LAYOUT = (BACKEND / 'tools/providers/mineru_http.py').is_file()
ROOT = BACKEND if EXPORTED_LAYOUT else BACKEND.parents[2]
sys.path.insert(0, str(BACKEND / 'src'))
TOOLS = ROOT / 'tools' if EXPORTED_LAYOUT else ROOT / 'workspace/tools'
ARTIFACTS = Path(os.environ.get('LOCALMM_ING_TEST_ARTIFACTS', str(
    ROOT / '.test-artifacts/ingestion' if EXPORTED_LAYOUT else
    ROOT / 'benchmark/experiments/ING-20261017-001/pipeline/manual_fixtures')))
DIGEST = 'a' * 64


def owned_pdf(page_count=1):
    """Create a small valid uncompressed PDF, independent of any user document."""
    kids = ' '.join(f'{3 + 2 * n} 0 R' for n in range(page_count))
    objects = [b'<< /Type /Catalog /Pages 2 0 R >>',
        f'<< /Type /Pages /Kids [{kids}] /Count {page_count} >>'.encode()]
    for n in range(page_count):
        objects.extend([f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Contents {4 + 2 * n} 0 R >>'.encode(),
            b'<< /Length 0 >>\nstream\n\nendstream'])
    data = bytearray(b'%PDF-1.4\n'); offsets = [0]
    for n, obj in enumerate(objects, 1):
        offsets.append(len(data)); data.extend(f'{n} 0 obj\n'.encode() + obj + b'\nendobj\n')
    xref = len(data); data.extend(f'xref\n0 {len(offsets)}\n0000000000 65535 f \n'.encode())
    for off in offsets[1:]: data.extend(f'{off:010d} 00000 n \n'.encode())
    data.extend(f'trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode())
    return bytes(data)


def archive(entries):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, value in entries:
            z.writestr(name, value)
    return out.getvalue()


def owned_png(width=1, height=1):
    """Valid one-pixel RGB PNG, generated wholly from authored pixel bytes."""
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0))
        + chunk(b'IDAT', zlib.compress(b'\x00\x20\x80\x40')) + chunk(b'IEND', b''))


class IngestionTests(unittest.TestCase):
    def test_reviewed_directory_and_bibliography_types_are_preserved(self):
        self.block.update(type='index', content='Chapter A ... (29)')
        self.structured['pages'][0]['blocks'].append({
            'type': 'ref_text', 'bbox': [0.1, 0.5, 0.9, 0.6],
            'content': '[1] Owned author. Example title. 2020.'})
        manifest, _ = self.invoke()
        doc = json.loads((self.book/manifest['artifacts']['normalized']['path']).read_text('utf-8'))
        self.assertEqual([row['type'] for row in doc['pages'][0]['blocks']], ['index', 'ref_text'])
        self.assertEqual(doc['pages'][0]['blocks'][0]['text'], 'Chapter A ... (29)')
        chunks = [json.loads(row) for row in (self.book/manifest['artifacts']['corpus']['path']).read_text('utf-8').splitlines()]
        self.assertTrue(any('index' in row['source_block_types'] for row in chunks))
        self.assertTrue(any('ref_text' in row['source_block_types'] for row in chunks))
        self.assertTrue(all(row['printed_page_start'] is None for row in chunks))

    def setUp(self):
        module = BACKEND / 'src/localmm_rag/ingestion.py'
        self.assertTrue(module.is_file(), 'PDF ingestion pipeline is not implemented')
        from localmm_rag import ingestion
        self.api = ingestion
        # Keep the immutable run layout below the legacy Windows MAX_PATH edge.
        self.root = ARTIFACTS / (self._testMethodName[5:23] + '_' + uuid.uuid4().hex[:8])
        self.root.mkdir(parents=True, exist_ok=False)
        self.source = self.root / 'uploaded.pdf'; self.source.write_bytes(owned_pdf())
        self.book = self.root / 'attempt'
        self.block = {'type': 'text', 'bbox': [0, 0, 1, 1], 'content': {'type': 'text', 'content': 'Owned knowledge test fact'}}
        self.structured = {'pages': [{'page_idx': 0, 'blocks': [self.block]}]}
        self.middle = {'pages': [{'page_idx': 0}]}
        self.model = {'pages': [{'page_idx': 0}]}
        self.extra_entries = []
        self.job_status = 'completed'; self.file_status = 'completed'
        self.missing_output = None; self.requests = []; self.embedding_calls = []
        self.digest = DIGEST

    def provider(self):
        spec = importlib.util.spec_from_file_location('owned_mineru_provider', TOOLS / 'providers/mineru_http.py')
        mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
        owner = self
        class FakeHTTP(mod.MinerUHTTPProvider):
            def _request(self, method, path, **kwargs):
                owner.requests.append((method, path, copy.deepcopy(kwargs)))
                files = {fmt: {'file_id': 'file-' + fmt} for fmt in ['markdown', 'middle_json', 'structured_content', 'zip'] if fmt != owner.missing_output}
                if path == '/v1/uploads': value = {'id': 'upload-1', 'status': 'pending'}
                elif path.endswith('/content') and method == 'PUT': value = {'status': 'uploaded'}
                elif path == '/v1/uploads/upload-1': value = {'id': 'upload-1', 'status': 'pending'}
                elif path.endswith('/complete'): value = {'status': 'completed', 'file': {'id': 'file-source'}}
                elif path == '/v1/parse/jobs': value = {'job_id': 'job-1', 'status': 'queued'}
                elif path == '/v1/parse/jobs/job-1': value = {'job_id': 'job-1', 'status': owner.job_status,
                    'files': [{'status': owner.file_status, 'name': '../../server-name.pdf', 'output_files': files}]}
                elif path.startswith('/v1/files/'):
                    entries = [('markdown.md', 'Owned knowledge test fact'),
                        ('middle_json.json', json.dumps(owner.middle)), ('model_output.json', json.dumps(owner.model)),
                        ('structured_content.json', json.dumps(owner.structured))] + owner.extra_entries
                    bodies = {'file-markdown': b'Owned knowledge test fact', 'file-middle_json': json.dumps(owner.middle).encode(),
                        'file-structured_content': json.dumps(owner.structured).encode(), 'file-zip': archive(entries)}
                    return {'status': 200, 'headers': {}, 'body': bodies[path.split('/')[3]]}
                else: raise AssertionError('Unexpected fake MinerU request: ' + path)
                return {'status': 200, 'headers': {}, 'body': json.dumps(value).encode()}
        return FakeHTTP

    def embedding(self, url, payload=None):
        self.embedding_calls.append((url, copy.deepcopy(payload)))
        if url.endswith('/api/tags'):
            return {'models': [{'name': 'bge-m3:567m-fp16', 'digest': self.digest}]}
        self.assertTrue(url.endswith('/api/embed'))
        self.assertIs(payload['truncate'], False)
        return {'embeddings': [[1.0] + [0.0] * 1023 for _ in payload['input']]}

    def invoke(self, pdf_page_count=1, **kwargs):
        stages = []
        with patch.object(self.api, '_provider_class', return_value=self.provider()), \
                patch.object(self.api, '_count_pdf_pages', return_value=pdf_page_count), \
                patch.object(self.api, '_embedding_json', side_effect=self.embedding):
            result = self.api.ingest_source(self.source, self.book, 'owned-book', 'Owned title', tools_root=TOOLS,
                version='v1', expected_embedding_digest=DIGEST, on_stage=lambda stage, details: stages.append(stage), **kwargs)
        return result, stages

    def assert_failed_without_ready(self):
        self.assertFalse((self.book / 'ready_manifest.json').exists())
        self.assertTrue((self.book / 'ingestion/failure.json').is_file())

    def test_pdf_without_images_has_complete_fingerprinted_ready_manifest(self):
        manifest, stages = self.invoke()
        self.assertEqual(stages, ['parsing', 'normalizing', 'indexing'])
        self.assertEqual(manifest['schema_version'], 'localmm-rag.book-ready.v1')
        self.assertEqual((manifest['source_kind'], manifest['locator_kind'], manifest['simulated']), ('pdf', 'pdf_page', False))
        self.assertEqual(manifest['version'], 'v1')
        required = {'source', 'normalized', 'corpus', 'corpus_manifest', 'coverage', 'bm25_index', 'bm25_manifest', 'dense_index', 'dense_manifest'}
        self.assertTrue(required <= set(manifest['artifacts']))
        for descriptor in manifest['artifacts'].values():
            path = self.book / descriptor['path']
            self.assertEqual(self.api.sha256_file(path), descriptor['sha256'])
            self.assertEqual(path.stat().st_size, descriptor['bytes'])
        self.assertTrue(list((self.book / 'parsed/http').glob('*.body')))
        self.assertTrue(list((self.book / 'ingestion/embedding').glob('*response.json')))
        self.assertTrue((self.book / 'parsed/outputs/zip.zip').is_file())
        dense = json.loads((self.book / manifest['artifacts']['dense_manifest']['path']).read_text('utf-8'))
        self.assertEqual(dense['model_digest'], DIGEST); self.assertIs(dense['truncate'], False)
        self.assertTrue(any(method == 'PUT' for method, _, _ in self.requests))

    def test_partial_job_never_becomes_ready(self):
        self.job_status = 'partial'
        with self.assertRaises(self.api.IngestionError): self.invoke()
        self.assert_failed_without_ready(); self.assertEqual(self.embedding_calls, [])

    def test_partial_parse_retains_available_raw_outputs_for_diagnosis(self):
        self.job_status = 'partial'
        with self.assertRaises(self.api.IngestionError): self.invoke()
        self.assert_failed_without_ready()
        self.assertTrue((self.book / 'parsed/outputs/zip.zip').is_file())
        self.assertTrue((self.book / 'parsed/outputs/structured_content.json').is_file())

    def test_unknown_job_never_becomes_ready(self):
        self.job_status = 'mystery'
        with self.assertRaises(self.api.IngestionError): self.invoke()
        self.assert_failed_without_ready()

    def test_partial_file_or_missing_output_never_becomes_ready(self):
        self.file_status = 'partial'
        with self.assertRaises(self.api.IngestionError): self.invoke()
        self.assert_failed_without_ready()
        self.assertTrue((self.book / 'parsed/outputs/zip.zip').is_file())

    def test_missing_zip_output_is_not_a_complete_parse(self):
        self.missing_output = 'zip'
        with self.assertRaises(self.api.IngestionError): self.invoke()
        self.assert_failed_without_ready()

    def test_real_source_page_count_mismatch_fails_before_indexing(self):
        self.middle['pages'].append({'page_idx': 1})
        with self.assertRaises(self.api.IngestionError): self.invoke()
        self.assert_failed_without_ready(); self.assertEqual(self.embedding_calls, [])

    def test_missing_referenced_image_fails_before_indexing(self):
        self.block.update(type='image', content={'image_path': 'images/missing.png'})
        with self.assertRaises(self.api.IngestionError): self.invoke()
        self.assert_failed_without_ready(); self.assertEqual(self.embedding_calls, [])

    def test_existing_image_and_its_caption_survive_corpus_and_asset_manifest(self):
        self.block.update(type='image', content={'image_path': 'images/owned.png',
            'caption': {'type': 'image_caption', 'content': 'Owned figure caption'}})
        self.extra_entries = [('images/owned.png', owned_png())]
        manifest, _ = self.invoke()
        assets = json.loads((self.book / manifest['artifacts']['assets_manifest']['path']).read_text('utf-8'))
        self.assertEqual(assets['assets'][0]['path'], 'images/owned.png')
        self.assertTrue(assets['assets'][0]['referenced'])
        chunks = (self.book / manifest['artifacts']['corpus']['path']).read_text('utf-8')
        self.assertIn('Owned figure caption', chunks); self.assertIn('images/owned.png', chunks)

    def test_zero_byte_referenced_image_is_not_a_preserved_asset(self):
        self.block.update(type='image', content={'image_path': 'images/owned.png',
            'caption': {'type': 'image_caption', 'content': 'Owned figure caption'}})
        self.extra_entries = [('images/owned.png', b'')]
        with self.assertRaises(self.api.IngestionError) as error: self.invoke()
        self.assertEqual(error.exception.code, 'missing_image')
        self.assert_failed_without_ready(); self.assertEqual(self.embedding_calls, [])

    def missing_visual_blocks(self, page_idx=0):
        # Mimic a completed parser's preserved table HTML and empty vector body.
        table = {'type': 'table', 'bbox': [0.1, 0.2, 0.9, 0.6],
            'content': {'type': 'table_body', 'content': '<table><tr><td>Owned value 12</td></tr></table>'}}
        image = {'type': 'image', 'bbox': [0.2, 0.7, 0.8, 0.9],
            'content': {'type': 'image_body', 'content': ''}}
        self.structured['pages'][page_idx]['blocks'].extend([table, image])

    def fake_renderer(self, command, **kwargs):
        self.assertEqual(command[0], 'owned-pdftoppm.exe')
        self.assertEqual(command[command.index('-f') + 1], str(getattr(self, 'render_expected_page', 1)))
        self.assertEqual(command[command.index('-l') + 1], str(getattr(self, 'render_expected_page', 1)))
        Path(command[-1] + '.png').write_bytes(owned_png())
        return type('Result', (), {'returncode': 0, 'stdout': 'owned render output', 'stderr': ''})()

    def test_missing_visual_default_stays_strict_without_rendering(self):
        self.missing_visual_blocks()
        with patch.object(self.api.subprocess, 'run') as renderer, self.assertRaises(self.api.IngestionError) as error:
            self.invoke()
        self.assertEqual(error.exception.code, 'missing_image'); renderer.assert_not_called()
        self.assert_failed_without_ready()

    def test_explicit_source_page_recovery_renders_once_and_preserves_raw_parser_output(self):
        self.missing_visual_blocks()
        expected_raw = copy.deepcopy(self.structured)
        with patch.object(self.api.subprocess, 'run', side_effect=self.fake_renderer) as renderer:
            manifest, _ = self.invoke(allow_source_page_recovery=True, pdftoppm_executable=Path('owned-pdftoppm.exe'))
        self.assertEqual(renderer.call_count, 1)
        self.assertEqual(renderer.call_args.kwargs['timeout'], 90)
        document = json.loads((self.book / manifest['artifacts']['normalized']['path']).read_text('utf-8'))
        visuals = document['pages'][0]['blocks'][1:]
        expected_path = 'images/source_pdf_page_0001.png'
        self.assertTrue(all(b['image_paths'] == [expected_path] for b in visuals))
        self.assertTrue(all(b['image_provenance'][0]['origin'] == 'source_pdf_page_recovery' for b in visuals))
        self.assertTrue(all(b['image_provenance'][0]['whole_page'] is True for b in visuals))
        self.assertIn('<table>', visuals[0]['html'])
        self.assertEqual(json.loads((self.book / 'parsed/outputs/structured_content.json').read_text('utf-8')), expected_raw)
        self.assertEqual(json.loads((self.book / 'parsed/unpacked/structured_content.json').read_text('utf-8')), expected_raw)
        proof = json.loads((self.book / manifest['artifacts']['source_page_recovery']['path']).read_text('utf-8'))
        page = proof['pages'][0]
        self.assertEqual(page['source_pdf_sha256'], manifest['source_sha256']); self.assertEqual(page['pdf_page'], 1)
        self.assertEqual(page['reason'], 'parser_missing_visual_asset'); self.assertEqual(page['scale_to'], 2400)
        self.assertEqual([b['block_id'] for b in page['blocks']], [b['block_id'] for b in visuals])
        self.assertEqual(page['blocks'][0]['bbox'], visuals[0]['bbox'])
        image = self.book / manifest['assets_root'] / expected_path
        self.assertEqual(page['sha256'], self.api.sha256_file(image))
        assets = json.loads((self.book / manifest['artifacts']['assets_manifest']['path']).read_text('utf-8'))
        self.assertEqual(assets['assets'][0]['origin'], 'source_pdf_page_recovery')
        self.assertEqual(assets['assets'][0]['sha256'], page['sha256'])

    def test_recovery_second_page_locator_uses_real_source_page_number(self):
        self.source.write_bytes(owned_pdf(page_count=2))
        self.middle['pages'].append({'page_idx': 1}); self.model['pages'].append({'page_idx': 1})
        self.structured['pages'].append({'page_idx': 1, 'blocks': [copy.deepcopy(self.block)]})
        self.missing_visual_blocks(page_idx=1); self.render_expected_page = 2
        with patch.object(self.api.subprocess, 'run', side_effect=self.fake_renderer) as renderer:
            manifest, _ = self.invoke(pdf_page_count=2, allow_source_page_recovery=True,
                pdftoppm_executable=Path('owned-pdftoppm.exe'))
        self.assertEqual(renderer.call_count, 1)
        proof = json.loads((self.book / manifest['artifacts']['source_page_recovery']['path']).read_text('utf-8'))
        self.assertEqual(proof['pages'][0]['pdf_page'], 2)
        self.assertEqual(proof['pages'][0]['image_path'], 'images/source_pdf_page_0002.png')
        self.assertTrue(all(b['block_id'].startswith('full_p0001_') for b in proof['pages'][0]['blocks']))

    def test_recovery_renderer_nonzero_cannot_become_ready(self):
        self.missing_visual_blocks()
        result = type('Result', (), {'returncode': 2, 'stdout': '', 'stderr': 'owned failure'})()
        with patch.object(self.api.subprocess, 'run', return_value=result), self.assertRaises(self.api.IngestionError):
            self.invoke(allow_source_page_recovery=True, pdftoppm_executable=Path('owned-pdftoppm.exe'))
        self.assert_failed_without_ready(); self.assertEqual(self.embedding_calls, [])
        records = list((self.book / 'ingestion/source_page_recovery').glob('*.json'))
        self.assertTrue(records); self.assertIn('owned failure', records[0].read_text('utf-8'))

    def test_recovery_invalid_or_oversized_png_cannot_become_ready(self):
        self.missing_visual_blocks()
        def bad_png(command, **kwargs):
            Path(command[-1] + '.png').write_bytes(owned_png(width=3000))
            return type('Result', (), {'returncode': 0, 'stdout': '', 'stderr': ''})()
        with patch.object(self.api.subprocess, 'run', side_effect=bad_png), self.assertRaises(self.api.IngestionError):
            self.invoke(allow_source_page_recovery=True, pdftoppm_executable=Path('owned-pdftoppm.exe'))
        self.assert_failed_without_ready(); self.assertEqual(self.embedding_calls, [])

    def test_recovery_source_mutation_during_rendering_cannot_become_ready(self):
        self.missing_visual_blocks()
        def changed_source(command, **kwargs):
            result = self.fake_renderer(command, **kwargs)
            Path(command[-2]).write_bytes(b'owned source mutation')
            return result
        with patch.object(self.api.subprocess, 'run', side_effect=changed_source), self.assertRaises(self.api.IngestionError) as error:
            self.invoke(allow_source_page_recovery=True, pdftoppm_executable=Path('owned-pdftoppm.exe'))
        self.assertEqual(error.exception.code, 'source_changed')
        self.assert_failed_without_ready(); self.assertEqual(self.embedding_calls, [])

    def test_recovery_missing_renderer_is_dependency_failure(self):
        self.missing_visual_blocks()
        with patch.object(self.api.shutil, 'which', return_value=None), self.assertRaises(self.api.IngestionError) as error:
            self.invoke(allow_source_page_recovery=True)
        self.assertEqual(error.exception.code, 'dependency_missing')
        self.assert_failed_without_ready()

    def test_recovery_refuses_existing_target_and_does_not_overwrite_parser_asset(self):
        self.missing_visual_blocks(); original = owned_png()
        self.extra_entries = [('images/source_pdf_page_0001.png', original)]
        with patch.object(self.api.subprocess, 'run') as renderer, self.assertRaises(self.api.IngestionError):
            self.invoke(allow_source_page_recovery=True, pdftoppm_executable=Path('owned-pdftoppm.exe'))
        renderer.assert_not_called()
        self.assertEqual((self.book / 'parsed/unpacked/images/source_pdf_page_0001.png').read_bytes(), original)
        self.assert_failed_without_ready()

    def test_recovery_requires_source_counter_binding(self):
        self.missing_visual_blocks(); original = self.api._parse_pdf
        def changed_counter(*args, **kwargs):
            value = original(*args, **kwargs)
            path = self.book / 'ingestion/pdf_count.json'
            counter = json.loads(path.read_text('utf-8')); counter['source_sha256'] = 'b' * 64
            path.write_text(json.dumps(counter), encoding='utf-8')
            return value
        with patch.object(self.api, '_parse_pdf', side_effect=changed_counter), \
                patch.object(self.api.subprocess, 'run') as renderer, self.assertRaises(self.api.IngestionError):
            self.invoke(allow_source_page_recovery=True, pdftoppm_executable=Path('owned-pdftoppm.exe'))
        renderer.assert_not_called(); self.assert_failed_without_ready()

    def test_recovery_configuration_must_be_explicit_boolean(self):
        with self.assertRaises(self.api.IngestionError): self.invoke(allow_source_page_recovery=1)
        self.assertEqual(self.requests, [])

    def test_unknown_meaningful_content_is_not_silently_dropped(self):
        self.block['type'] = 'future_unknown'
        with self.assertRaises(self.api.IngestionError): self.invoke()
        self.assert_failed_without_ready(); self.assertEqual(self.embedding_calls, [])

    def test_model_digest_mismatch_fails_before_embedding(self):
        self.digest = 'b' * 64
        with self.assertRaises(self.api.IngestionError): self.invoke()
        self.assert_failed_without_ready()
        self.assertFalse(any(url.endswith('/api/embed') for url, _ in self.embedding_calls))

    def test_mid_embedding_identity_change_retains_raw_vectors_but_not_ready(self):
        original = self.embedding
        def changes_after_vector(url, payload=None):
            result = original(url, payload)
            if url.endswith('/api/embed'): self.digest = 'b' * 64
            return result
        with patch.object(self, 'embedding', side_effect=changes_after_vector), self.assertRaises(self.api.IngestionError):
            self.invoke()
        self.assert_failed_without_ready()
        responses = [json.loads(p.read_text('utf-8')) for p in (self.book / 'ingestion/embedding').glob('*response.json')]
        self.assertTrue(any('embeddings' in r for r in responses))

    def test_failed_embedding_call_has_its_own_request_error_checkpoint(self):
        original = self.embedding
        def fails(url, payload=None):
            if url.endswith('/api/embed'): raise RuntimeError('owned embedding failure')
            return original(url, payload)
        with patch.object(self, 'embedding', side_effect=fails), self.assertRaises(self.api.IngestionError):
            self.invoke()
        self.assert_failed_without_ready()
        errors = list((self.book / 'ingestion/embedding').glob('*error.json'))
        self.assertEqual(len(errors), 1)
        self.assertIn('owned embedding failure', errors[0].read_text('utf-8'))

    def test_existing_attempt_cannot_be_overwritten(self):
        self.book.mkdir(); (self.book / 'normalized').mkdir()
        marker = self.book / 'normalized/original'; marker.write_bytes(b'keep')
        with self.assertRaises((self.api.IngestionError, FileExistsError)): self.invoke()
        self.assertEqual(marker.read_bytes(), b'keep'); self.assertEqual(self.requests, [])

    def test_native_text_is_explicitly_unsupported_without_fake_pdf_pages(self):
        self.source = self.root / 'uploaded.md'; self.source.write_text('# Owned\nFact', encoding='utf-8')
        with self.assertRaises(self.api.IngestionError) as error: self.invoke()
        self.assertEqual(error.exception.code, 'not_supported'); self.assertEqual(self.requests, [])

    def test_zip_rejects_traversal_drive_and_duplicate_paths_before_writing(self):
        for n, entries in enumerate([[('../outside', b'bad')], [('C:/outside', b'bad')], [('a', b'1'), ('A', b'2')], [('a', b'1'), ('a/b', b'2')]]):
            with self.subTest(entries=entries):
                z = self.root / f'bad{n}.zip'; z.write_bytes(archive(entries)); dest = self.root / f'out{n}'
                with self.assertRaises(self.api.IngestionError): self.api.safe_extract_zip(z, dest)
                self.assertFalse(dest.exists())

    def test_zip_rejects_symlink_and_bomb_and_existing_destination(self):
        symlink = zipfile.ZipInfo('link'); symlink.create_system = 3; symlink.external_attr = (stat.S_IFLNK | 0o777) << 16
        for n, entries in enumerate([[(symlink, b'target')], [('large', b'0' * 100000)]]):
            z = self.root / f'bad{n}.zip'; z.write_bytes(archive(entries)); dest = self.root / f'out{n}'
            with self.assertRaises(self.api.IngestionError): self.api.safe_extract_zip(z, dest)
            self.assertFalse(dest.exists())
        z = self.root / 'valid.zip'; z.write_bytes(archive([('owned', b'fact')]))
        dest = self.root / 'existing'; dest.mkdir()
        with self.assertRaises((self.api.IngestionError, FileExistsError)): self.api.safe_extract_zip(z, dest)

    def test_pdfinfo_counter_checks_positive_pages_and_timeout(self):
        result = type('Result', (), {'returncode': 0, 'stdout': 'Pages:           1\n', 'stderr': ''})()
        with patch.object(self.api.subprocess, 'run', return_value=result) as run:
            # Force the portable command boundary even on a host with pypdf.
            self.assertEqual(self.api._count_pdf_pages(self.source, Path('pdfinfo-owned.exe')), 1)
        self.assertEqual(run.call_args.kwargs['timeout'], 30)
        self.assertIn(str(self.source), run.call_args.args[0])
        result.stdout = 'Pages: 0\n'
        with patch.object(self.api.subprocess, 'run', return_value=result), self.assertRaises(self.api.IngestionError):
            self.api._count_pdf_pages(self.source, Path('pdfinfo-owned.exe'))

    def test_pdf_counter_retains_actual_command_stdout_and_source_hash(self):
        result = type('Result', (), {'returncode': 0, 'stdout': 'Pages: 1\n', 'stderr': 'owned warning'})()
        record = self.root / 'counter.json'
        with patch.object(self.api.subprocess, 'run', return_value=result):
            self.assertEqual(self.api._count_pdf_pages(self.source, Path('pdfinfo-owned.exe'), record_path=record), 1)
        details = json.loads(record.read_text('utf-8'))
        self.assertEqual(details['stdout'], result.stdout); self.assertEqual(details['stderr'], result.stderr)
        self.assertEqual(details['source_sha256'], self.api.sha256_file(self.source))
        self.assertEqual(details['command'], ['pdfinfo-owned.exe', str(self.source)])


if __name__ == '__main__': unittest.main()
