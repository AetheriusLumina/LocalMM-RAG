"""Isolated conversion configuration and failure auditing, before ready/indexing."""
import hashlib
import importlib.util
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch
import uuid

import test_ingestion as fixtures
from test_native_document import docx_fixture


class DocumentConverterTests(unittest.TestCase):
    def api(self):
        self.assertIsNotNone(importlib.util.find_spec('localmm_rag.document_converter'),'Document converter missing')
        from localmm_rag import document_converter
        return document_converter
    def prepare(self):
        root=fixtures.ARTIFACTS/('doc_convert_'+uuid.uuid4().hex[:8]);(root/'tools/bin').mkdir(parents=True)
        binary=root/'tools/bin/pandoc';binary.write_bytes(b'owned fixture program bytes; never execute')
        cls=self.api().DockerDocumentConverter
        return root,cls(pandoc_root=root/'tools',pandoc_sha256=hashlib.sha256(binary.read_bytes()).hexdigest())
    def test_pandoc_identity_is_checked_before_container_commands(self):
        root,converter=self.prepare();(root/'tools/bin/pandoc').write_bytes(b'changed')
        source=root/'source.md';source.write_text('owned',encoding='utf-8')
        with patch('localmm_rag.document_converter.subprocess.run') as run:
            with self.assertRaises(ValueError):converter(source,root/'audit')
            run.assert_not_called()
    def test_mutable_image_tags_and_invalid_container_names_are_rejected(self):
        root,_=self.prepare();cls=self.api().DockerDocumentConverter
        for option in ({'image':'gotenberg/gotenberg:latest'},{'analysis_container':'bad/name'}):
            with self.subTest(option=option),self.assertRaises(ValueError):
                cls(pandoc_root=root/'tools',pandoc_sha256='a'*64,**option)
    def test_unsupported_word_object_is_rejected_before_any_docker_work(self):
        root,converter=self.prepare();source=root/'source.docx';original=docx_fixture('<w:p><w:object/></w:p>');source.write_bytes(original)
        with patch('localmm_rag.document_converter.subprocess.run') as run:
            with self.assertRaises(ValueError):converter(source,root/'audit')
            run.assert_not_called()
        self.assertEqual(source.read_bytes(),original)
    def test_host_timeout_keeps_partial_output_and_does_not_assert_worker_exit(self):
        root,converter=self.prepare();audit=root/'command';audit.mkdir()
        error=subprocess.TimeoutExpired('docker',95,output=b'partial-native',stderr=b'partial-error')
        with patch('localmm_rag.document_converter.subprocess.run',side_effect=error):
            with self.assertRaises(ValueError):converter._run(['owned-fake'],audit,'probe',timeout=95)
        self.assertEqual((audit/'probe.partial_stdout.bin').read_bytes(),b'partial-native')
        self.assertEqual((audit/'probe.partial_stderr.log').read_bytes(),b'partial-error')
        import json
        self.assertFalse(json.loads((audit/'probe.failure.json').read_text())['exit_confirmed'])
    def test_package_serialization_control_keeps_all_non_wrapper_bytes(self):
        source=docx_fixture();normalized,proof=self.api().canonical_docx(source)
        self.assertEqual(proof['source_sha256'],hashlib.sha256(source).hexdigest())
        self.assertTrue(proof['expanded_xml_equal']);self.assertTrue(proof['other_parts_byte_equal'])
        self.assertIsInstance(normalized,bytes)
    def test_uncertain_start_still_attempts_to_stop_the_owned_container(self):
        root,converter=self.prepare();source=root/'source.md';source.write_text('owned',encoding='utf-8')
        import json
        def result(command,**kwargs):
            if command[1]=='run':raise subprocess.TimeoutExpired(command,100,output=b'partial-container-id')
            if command[1]=='inspect':
                state=[{'State':{'Status':'exited'},'Image':'owned-image','HostConfig':{'NetworkMode':'none','ReadonlyRootfs':True}}]
                return subprocess.CompletedProcess(command,0,json.dumps(state).encode(),b'')
            return subprocess.CompletedProcess(command,0,b'owned-container',b'')
        with patch('localmm_rag.document_converter.subprocess.run',side_effect=result) as run:
            with self.assertRaises(ValueError):converter(source,root/'audit')
        self.assertIn('stop',[call.args[0][1] for call in run.call_args_list])


if __name__=='__main__':unittest.main()
