"""Interrupted experiments must retain the same audit as uninterrupted runs."""
from pathlib import Path
import json
import sys
import tempfile
import unittest
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from localmm_rag.embedding_index import build_embedding_index


class ToyEncoder:
    def __init__(self,fail=False):
        self.fail=fail;self.calls=0;self.identity={'repo_id':'toy','revision':'fixed'}
        self.protocol={'dimensions':2};self.stats={}

    def encode(self,items,role):
        self.calls+=1
        if self.fail and self.calls==2:raise RuntimeError('simulated interruption')
        self.stats={'inputs':len(items),'seconds':.1,'peak_allocated_bytes':self.calls}
        return np.tile(np.array([[1.,0.]],dtype=np.float32),(len(items),1)),[{'tokens':len(t),'truncated':False} for t in items]


class EmbeddingCheckpointTests(unittest.TestCase):
    def test_partial_temporary_checkpoint_does_not_hide_complete_prefix(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as directory:
            root=Path(directory)
            with self.assertRaises(RuntimeError):
                build_embedding_index(ToyEncoder(fail=True),['first','second'],['a','b'],root,'signature','inputs',batch_size=1)
            partial=root/'checkpoint_000002.pending.npz';partial.write_bytes(b'interrupted ZIP')
            _,_,meta,_=build_embedding_index(ToyEncoder(),['first','second'],['a','b'],root,'signature','inputs',batch_size=1)
            self.assertEqual(meta['resumed_documents'],1);self.assertEqual(partial.read_bytes(),b'interrupted ZIP')

    def test_partial_manifest_is_retained_and_recovered(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as directory:
            root=Path(directory)
            build_embedding_index(ToyEncoder(),['first'],['a'],root,'signature','inputs')
            (root/'manifest.json').write_text('{"interrupted":',encoding='utf-8')
            _,_,_,cached=build_embedding_index(ToyEncoder(),['first'],['a'],root,'signature','inputs')
            self.assertTrue(cached)
            retained=list(root.glob('manifest_incomplete_*.json'))
            self.assertEqual(len(retained),1);self.assertEqual(retained[0].read_text(encoding='utf-8'),'{"interrupted":')

    def test_resume_keeps_prefix_audit_and_each_checkpoint(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as directory:
            root=Path(directory);model=ToyEncoder(fail=True)
            with self.assertRaises(RuntimeError):
                build_embedding_index(model,['first','second'],['a','b'],root,'signature','inputs',batch_size=1)
            earlier=list(root.glob('checkpoint_*.npz'))
            self.assertEqual(len(earlier),1);original=earlier[0].read_bytes()
            ids,vectors,meta,cached=build_embedding_index(ToyEncoder(),['first','second'],['a','b'],root,'signature','inputs',batch_size=1)
            self.assertEqual(ids,['a','b']);self.assertFalse(cached)
            self.assertEqual([r['tokens'] for r in meta['token_audit']],[5,6])
            self.assertEqual(len(meta['batch_stats']),2);self.assertEqual(meta['resumed_documents'],1)
            self.assertEqual(len(list(root.glob('checkpoint_*.npz'))),2)
            self.assertEqual(earlier[0].read_bytes(),original)

    def test_orphan_final_recovers_manifest_from_self_contained_data(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as directory:
            root=Path(directory)
            _,_,expected,_=build_embedding_index(ToyEncoder(),['first'],['a'],root,'signature','inputs')
            (root/'manifest.json').rename(root/'simulated_old_manifest.json')
            _,_,actual,cached=build_embedding_index(ToyEncoder(),['first'],['a'],root,'signature','inputs')
            self.assertTrue(cached);self.assertEqual(actual['token_audit'],expected['token_audit'])
            self.assertTrue((root/'manifest.json').is_file())

    def test_changed_signature_and_broken_audit_are_rejected(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as directory:
            root=Path(directory)
            build_embedding_index(ToyEncoder(),['first'],['a'],root,'signature','inputs')
            with self.assertRaises(ValueError):
                build_embedding_index(ToyEncoder(),['first'],['a'],root,'changed','inputs')
            path=root/'dense_index.npz'
            with np.load(path,allow_pickle=False) as saved:data={k:saved[k] for k in saved.files}
            meta=json.loads(data['metadata_json'].item());meta['token_audit']=[]
            data['metadata_json']=np.asarray(json.dumps(meta));np.savez_compressed(path,**data)
            with self.assertRaises(ValueError):
                build_embedding_index(ToyEncoder(),['first'],['a'],root,'signature','inputs')
