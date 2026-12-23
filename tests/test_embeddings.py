"""Scientific adapter guards: a runnable model can still be the wrong experiment."""
from pathlib import Path
import hashlib
import json
import sys
import tempfile
import unittest
import torch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from localmm_rag.embeddings import pool_embedding,validate_lengths,format_text,verify_checkpoint,loading_info_json,embedding_signature,linear_patch_projection,channels_last_patch_projection


class EmbeddingProtocolTests(unittest.TestCase):
    def test_channels_last_layout_preserves_patch_values_and_output(self):
        conv=torch.nn.Conv3d(3,5,kernel_size=(2,4,4),stride=(2,4,4)).double()
        patches=torch.randn(7,96,dtype=torch.float64)
        expected=conv(patches.reshape(-1,3,2,4,4)).reshape(-1,5)
        conv.to(memory_format=torch.channels_last_3d)
        actual=channels_last_patch_projection(conv,patches)
        self.assertTrue(torch.allclose(actual,expected,atol=1e-12,rtol=1e-12))

    def test_nonoverlapping_patch_projection_matches_conv3d(self):
        torch.manual_seed(7)
        conv=torch.nn.Conv3d(3,5,kernel_size=(2,4,4),stride=(2,4,4),bias=True).double()
        patches=torch.randn(7,3*2*4*4,dtype=torch.float64)
        expected=conv(patches.reshape(-1,3,2,4,4)).reshape(-1,5)
        actual=linear_patch_projection(conv,patches)
        self.assertTrue(torch.allclose(actual,expected,atol=1e-12,rtol=1e-12))
        self.assertTrue(torch.equal(conv.weight,conv.weight.detach()))

    def test_patch_projection_rejects_overlap_or_wrong_shape(self):
        for conv,patches in [(torch.nn.Conv3d(3,5,2,stride=1),torch.ones(2,24)),
                             (torch.nn.Conv3d(3,5,2,stride=2),torch.ones(2,23))]:
            with self.assertRaises(ValueError):linear_patch_projection(conv,patches)

    def test_ollama_identity_and_actual_runtime_files_change_signature(self):
        original=embedding_signature('source',{'model':'bge','digest':'a'},{},['q'],'code')
        self.assertNotEqual(original,embedding_signature('source',{'model':'bge','digest':'b'},{},['q'],'code'))
        identity={'repo_id':'a','revision':'r','runtime_files':[{'path':'config.json','sha256':'a'}]}
        self.assertNotEqual(embedding_signature('source',identity,{},['q'],'code'),
            embedding_signature('source',identity|{'runtime_files':[{'path':'config.json','sha256':'b'}]},{},['q'],'code'))

    def test_loaded_configuration_bytes_are_fingerprinted(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as directory:
            root=Path(directory);(root/'model.safetensors').write_bytes(b'weights')
            (root/'config.json').write_text('{"is_causal":false}',encoding='utf-8')
            record={'repo_id':'official/model','revision':'fixed','verified_weights':[{'path':'model.safetensors','sha256':hashlib.sha256(b'weights').hexdigest(),'bytes':7}]}
            (root/'LOCALMM_DOWNLOAD.json').write_text(json.dumps(record),encoding='utf-8')
            first=verify_checkpoint(root,'official/model','fixed')
            self.assertIn('config.json',[r['path'] for r in first['runtime_files']])
            (root/'config.json').write_text('{"is_causal":true}',encoding='utf-8')
            second=verify_checkpoint(root,'official/model','fixed')
            self.assertNotEqual(first['runtime_files'],second['runtime_files'])
    def test_changed_prompt_checkpoint_source_or_order_cannot_resume_old_vectors(self):
        identity={'repo_id':'a','revision':'r','verified_weights':[{'sha256':'weights'}]}
        expected=embedding_signature('source',identity,{'prompt':'p'},['a','b'],'code')
        for source,model,options,ids,code in [
            ('different',identity,{'prompt':'p'},['a','b'],'code'),
            ('source',identity|{'revision':'other'},{'prompt':'p'},['a','b'],'code'),
            ('source',identity,{'prompt':'changed'},['a','b'],'code'),
            ('source',identity,{'prompt':'p'},['b','a'],'code'),
            ('source',identity,{'prompt':'p'},['a','b'],'new code')]:
            self.assertNotEqual(expected,embedding_signature(source,model,options,ids,code))
    def test_upstream_loading_sets_remain_complete_json_metadata(self):
        info=loading_info_json({'missing_keys':set(),'unexpected_keys':{'z','a'}})
        self.assertEqual(json.loads(json.dumps(info)),{'missing_keys':[],'unexpected_keys':['a','z']})
    def test_mean_pool_ignores_padding_then_normalizes(self):
        hidden=torch.tensor([[[2.,0.],[0.,4.],[99.,99.]]])
        result=pool_embedding(hidden,torch.tensor([[1,1,0]]),'mean')
        self.assertTrue(torch.allclose(result,torch.tensor([[.4472136,.8944272]]),atol=1e-6))

    def test_last_pool_handles_both_padding_directions(self):
        hidden=torch.tensor([[[1.,0.],[0.,2.],[99.,99.]],[[99.,99.],[1.,0.],[0.,2.]]])
        result=pool_embedding(hidden,torch.tensor([[1,1,0],[0,1,1]]),'last')
        self.assertTrue(torch.equal(result,torch.tensor([[0.,1.],[0.,1.]])))

    def test_empty_invalid_or_nonfinite_inputs_are_rejected(self):
        hidden=torch.ones((1,2,2))
        for mask in [torch.tensor([[0,0]]),torch.tensor([[1,2]]),torch.ones((2,2))]:
            with self.assertRaises(ValueError):pool_embedding(hidden,mask,'mean')
        for values in [torch.zeros((1,2,2)),torch.full((1,2,2),float('nan'))]:
            with self.assertRaises(ValueError):pool_embedding(values,torch.ones((1,2)),'last')

    def test_overlength_input_fails_instead_of_truncating(self):
        self.assertEqual(validate_lengths(torch.tensor([[1,1,0],[0,1,1]]),2),[2,2])
        with self.assertRaises(ValueError):validate_lengths(torch.tensor([[1,1,1]]),2)

    def test_nemotron_official_prefix_and_role_are_explicit(self):
        self.assertEqual(format_text('nemotron','天气问题','query'),'query: 天气问题')
        self.assertEqual(format_text('nemotron','教材正文','document'),'passage: 教材正文')
        self.assertEqual(format_text('qwen_vl','教材正文','document'),'教材正文')
        for text,role in [('', 'query'),('x','unknown')]:
            with self.assertRaises(ValueError):format_text('nemotron',text,role)

    def test_changed_checkpoint_bytes_or_identity_cannot_be_used(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as directory:
            root=Path(directory);(root/'model.safetensors').write_bytes(b'weights')
            record={'repo_id':'official/model','revision':'fixed','verified_weights':[{'path':'model.safetensors','sha256':hashlib.sha256(b'weights').hexdigest(),'bytes':7}]}
            (root/'LOCALMM_DOWNLOAD.json').write_text(json.dumps(record),encoding='utf-8')
            self.assertEqual(verify_checkpoint(root,'official/model','fixed')['revision'],'fixed')
            with self.assertRaises(ValueError):verify_checkpoint(root,'official/model','changed')
            (root/'model.safetensors').write_bytes(b'corrupt')
            with self.assertRaises(ValueError):verify_checkpoint(root,'official/model','fixed')
