"""Native table identity is distinct from a generated, one-page PDF view."""
import copy
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import runpy
import sys
from types import ModuleType,SimpleNamespace
import unittest
from unittest.mock import patch

import test_ingestion as fixtures

CSV='站点,数值,说明\n南京,18.5,"p/ρ, 保留逗号"\n'.encode('utf-8-sig')
HTML='<table><tr><th>站点</th><th>数值</th><th>说明</th></tr><tr><td>南京</td><td>18.5</td><td>p/ρ, 保留逗号</td></tr></table>'
def middle(html=HTML):
    return {'metadata':{'file_suffix':'csv','document':{'page_count':1,'page_count_kind':'logical'}},
        'pages':[{'page_idx':0,'blocks':[{'type':'table','content':[{'type':'table_body','content':html}]}]}]}

class NativeCsvTests(unittest.TestCase):
    def api(self):
        self.assertIsNotNone(importlib.util.find_spec('localmm_rag.native_csv'),'Native CSV adapter missing')
        from localmm_rag import native_csv
        return native_csv
    def test_unicode_and_quoted_cells_are_preserved_exactly(self):
        checked=self.api().validate_csv_cells(CSV,middle())
        self.assertEqual(checked['row_count'],2);self.assertEqual(checked['cell_count'],6)
        self.assertEqual(len(checked['rows_sha256']),64)
    def test_lost_or_changed_cell_fails_instead_of_registering_partial_table(self):
        with self.assertRaises(ValueError):self.api().validate_csv_cells(CSV,middle(HTML.replace('18.5','18')))
    def test_wrong_encoding_and_native_page_kind_are_not_silently_guessed(self):
        with self.assertRaises(ValueError):self.api().validate_csv_cells('站点,值'.encode('gbk'),middle())
        changed=middle();changed['metadata']['document']['page_count_kind']='physical'
        with self.assertRaises(ValueError):self.api().validate_csv_cells(CSV,changed)
    def test_external_asset_or_extra_logical_page_is_not_treated_as_single_table(self):
        changed=middle();changed['pages'].append(copy.deepcopy(changed['pages'][0]))
        with self.assertRaises(ValueError):self.api().validate_csv_cells(CSV,changed)
        changed=middle();changed['pages'][0]['blocks'].append({'type':'image','image_path':'https://example.invalid/x'})
        with self.assertRaises(ValueError):self.api().validate_csv_cells(CSV,changed)
    def test_empty_tables_and_ragged_rows_are_explicitly_outside_first_adapter(self):
        for source in (b'',b'one,two\nthree\n'):
            with self.subTest(source=source),self.assertRaises(ValueError):self.api().validate_csv_cells(source,middle())
    def test_renderer_configuration_is_not_inferred_from_untrusted_material(self):
        cls=self.api().DockerCsvRenderer
        for value in ('', 'bad/name', 'space name'):
            with self.subTest(value=value),self.assertRaises(ValueError):cls(container=value)
    def test_renderer_timeout_keeps_partial_bytes_and_unknown_exit(self):
        f=NativeCsvPipelineTests().prepare();audit=f.root/'render-timeout'
        error=subprocess.TimeoutExpired('docker',95,output=b'partial-pdf',stderr=b'partial-stderr')
        with patch('localmm_rag.native_csv.subprocess.run',side_effect=error):
            with self.assertRaises(ValueError):self.api().DockerCsvRenderer()(middle(),audit)
        self.assertEqual((audit/'partial_stdout.bin').read_bytes(),b'partial-pdf')
        self.assertEqual((audit/'partial_stderr.log').read_bytes(),b'partial-stderr')
        self.assertIs(json.loads((audit/'failure.json').read_text())['group_exit_confirmed'],False)
    def test_worker_projection_retains_required_producer_and_drops_resource_fields(self):
        value=middle();value['metadata']['producer']={'name':'mineru','version':'fixture'}
        value['pages'][0]['blocks'][0]['image_path']='https://example.invalid/not-allowed'
        package=ModuleType('mineru');package.__path__=[];types=ModuleType('mineru.types');render=ModuleType('mineru.render');seen=[]
        class Model:
            @staticmethod
            def from_json(raw):
                decoded=json.loads(raw)
                if 'producer' not in decoded['metadata']:raise ValueError('Required producer missing')
                return decoded
        types.MiddleJson=Model;render.PdfLayout=SimpleNamespace(REFLOW='reflow')
        def output(model,**kwargs):seen.append(model);return b'%PDF-fixture'
        render.render_pdf=output;target=io.BytesIO()
        worker=fixtures.BACKEND/'src/localmm_rag/native_pdf_worker.py'
        with patch.dict(sys.modules,{'mineru':package,'mineru.types':types,'mineru.render':render}),\
             patch('sys.stdin',SimpleNamespace(buffer=io.BytesIO(json.dumps(value).encode()))),patch('sys.stdout',SimpleNamespace(buffer=target)):
            runpy.run_path(str(worker),run_name='__main__')
        self.assertEqual(seen[0]['metadata']['producer'],value['metadata']['producer'])
        self.assertNotIn('image_path',seen[0]['pages'][0]['blocks'][0])

class NativeCsvPipelineTests(unittest.TestCase):
    def prepare(self):
        fixture=fixtures.IngestionTests('test_pdf_without_images_has_complete_fingerprinted_ready_manifest');fixture.setUp()
        source=fixture.root/'sample.csv';source.write_bytes(CSV);fixture.source=source
        fixture.middle=middle();fixture.model={'pages':[{'page_idx':0}]}
        fixture.structured={'pages':[{'page_idx':0,'blocks':middle()['pages'][0]['blocks']}]}
        return fixture
    def test_default_remains_pdf_only(self):
        f=self.prepare()
        with self.assertRaises(f.api.IngestionError):
            f.api.ingest_source(f.source,f.book,'owned-book','Native CSV',tools_root=fixtures.TOOLS,expected_embedding_digest=fixtures.DIGEST)
        self.assertFalse(f.book.exists())
    def test_oversized_native_source_is_rejected_before_parser_work(self):
        f=self.prepare();f.source.write_bytes(b'x'*(2*1024*1024+1))
        with patch.object(f.api,'_provider_class') as provider:
            with self.assertRaises(f.api.IngestionError):
                f.api.ingest_source(f.source,f.book,'owned-book','Native CSV',tools_root=fixtures.TOOLS,
                    expected_embedding_digest=fixtures.DIGEST,native_pdf_renderer=lambda *a:fixtures.owned_pdf())
            provider.assert_not_called()
    def invoke(self, f, pages=1):
        def count(source,executable=None,record_path=None):
            f.api._write(record_path,{'page_count':pages,'source_sha256':f.api.sha256_file(source)});return pages
        def render_page(source,assets,page,sha,record_path,**kw):
            path=assets/'view.png';path.write_bytes(fixtures.owned_png())
            return {'source_pdf_sha256':sha,'pdf_page':page,'image_path':'view.png',
                'sha256':f.api.sha256_file(path),'bytes':path.stat().st_size}
        renderer=lambda value,audit:fixtures.owned_pdf(pages)
        with patch.object(f.api,'_provider_class',return_value=f.provider()),patch.object(f.api,'_count_pdf_pages',side_effect=count),\
             patch.object(f.api,'_render_source_page',side_effect=render_page),patch.object(f.api,'_embedding_json',side_effect=f.embedding):
            return f.api.ingest_source(f.source,f.book,'owned-book','Native CSV',tools_root=fixtures.TOOLS,
                expected_embedding_digest=fixtures.DIGEST,native_pdf_renderer=renderer)
    def test_one_page_native_table_keeps_original_and_derived_source_separately(self):
        f=self.prepare();result=self.invoke(f)
        self.assertEqual((result['source_kind'],result['locator_kind']),('csv','rendered_pdf_page'))
        self.assertEqual(result['source_sha256'],hashlib.sha256(CSV).hexdigest())
        self.assertNotEqual(result['source_pdf_sha256'],result['source_sha256'])
        artifacts=result['artifacts'];self.assertEqual((f.book/artifacts['source']['path']).read_bytes(),CSV)
        self.assertTrue((f.book/artifacts['rendered_pdf']['path']).read_bytes().startswith(b'%PDF'))
        document=json.loads((f.book/artifacts['normalized']['path']).read_text(encoding='utf-8'))
        self.assertEqual(document['source']['pdf'],artifacts['rendered_pdf']['path'])
        self.assertEqual(document['source']['native'],artifacts['source']['path'])
        payloads=[kwargs['json_body'] for method,path,kwargs in f.requests if path=='/v1/parse/jobs']
        self.assertIsNone(payloads[0]['files'][0]['page_range'])
        self.assertEqual(payloads[0]['tier'],'flash')
    def test_multiple_rendered_pages_fail_without_truncation_or_ready(self):
        f=self.prepare()
        try:
            with self.assertRaisesRegex(f.api.IngestionError,'one|single|page'):self.invoke(f,pages=2)
        except TypeError:self.fail('Native renderer integration missing')
        f.assert_failed_without_ready()
    def test_original_and_verified_middle_are_canonical_if_other_export_disagrees(self):
        f=self.prepare()
        f.structured['pages'][0]['blocks'][0]['content'][0]['content']=HTML.replace('18.5','999.0')
        result=self.invoke(f)
        doc=json.loads((f.book/result['artifacts']['normalized']['path']).read_text(encoding='utf-8'))
        self.assertIn('18.5',doc['pages'][0]['blocks'][0]['text']);self.assertNotIn('999.0',doc['pages'][0]['blocks'][0]['text'])
        self.assertEqual(doc['pages'][0]['blocks'][0]['html'],HTML)

if __name__=='__main__':unittest.main()
