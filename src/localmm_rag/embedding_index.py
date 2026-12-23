"""Self-contained, immutable embedding checkpoints with complete prefix audit.

Every completed batch has a distinct checkpoint. A final NPZ includes its own
metadata, so an interrupted manifest write can recover without inventing data.
No pickle or deletion is used. Older experiment formats remain untouched.
"""
import json
import os
from pathlib import Path
import re
import time
import uuid
import numpy as np
from .indexing import sha256_file,write_json


def _validate(ids,vectors,meta,expected_ids,signature,dimensions):
    if (meta.get('signature')!=signature or ids!=expected_ids[:len(ids)] or not ids
        or vectors.shape!=(len(ids),dimensions) or not np.isfinite(vectors).all()
        or not np.allclose(np.linalg.norm(vectors,axis=1),1.,atol=1e-4)):
        raise ValueError('Embedding checkpoint signature, order, dimensions or normalized values differ')
    audit,stats=meta.get('token_audit',[]),meta.get('batch_stats',[])
    if len(audit)!=len(ids) or sum(s.get('inputs',0) for s in stats)!=len(ids):
        raise ValueError('Checkpoint audit does not cover every stored embedding')
    if any(r.get('truncated') is not False or not isinstance(r.get('tokens'),int) or r['tokens']<1 for r in audit):
        raise ValueError('Invalid or truncated checkpoint token audit')


def _save(path,ids,vectors,meta):
    if path.exists():raise FileExistsError('Refusing to overwrite an experiment checkpoint')
    temporary=path.with_name(path.stem+'.pending_'+uuid.uuid4().hex+'.npz')
    np.savez_compressed(temporary,chunk_ids=np.asarray(ids),vectors=vectors,
                        metadata_json=np.asarray(json.dumps(meta,ensure_ascii=False,allow_nan=False)))
    os.replace(temporary,path)


def _manifest(path,meta):
    """An incomplete manifest is evidence: retain its bytes before recovery."""
    if path.exists():
        try:published=json.loads(path.read_text(encoding='utf-8'))
        except (json.JSONDecodeError,UnicodeDecodeError):
            path.rename(path.with_name('manifest_incomplete_'+uuid.uuid4().hex+'.json'))
        else:
            if published!=meta:raise ValueError('Final index manifest differs')
            return
    temporary=path.with_name('manifest_pending_'+uuid.uuid4().hex+'.json')
    write_json(temporary,meta);os.replace(temporary,path)


def build_embedding_index(model,items,ids,folder,signature,inputs_sha256,batch_size=32,validate_source=None):
    """Resume exact inputs; return IDs, matrix, complete metadata and cache flag."""
    if not ids or len(ids)!=len(items) or len(set(ids))!=len(ids) or batch_size<1:
        raise ValueError('Nonempty unique IDs and matching items required')
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    final,manifest=folder/'dense_index.npz',folder/'manifest.json'
    dimensions=model.protocol['dimensions'];start=0
    vectors=np.empty((len(ids),dimensions),dtype=np.float32)
    meta={'schema':'localmm.embedding.checkpoint.v1','signature':signature,'inputs_sha256':inputs_sha256,
          'model_identity':model.identity,'protocol':model.protocol,'token_audit':[],'batch_stats':[],
          'documents':0,'resumed_documents':0,'seconds_this_execution':0.}
    artifacts=sorted(p for p in folder.glob('checkpoint_*.npz') if re.fullmatch(r'checkpoint_\d{6}\.npz',p.name))
    artifact=final if final.exists() else (artifacts[-1] if artifacts else None)
    if artifact:
        with np.load(artifact,allow_pickle=False) as saved:
            cached_ids=saved['chunk_ids'].tolist();cached=saved['vectors'].copy()
            meta=json.loads(saved['metadata_json'].item())
        _validate(cached_ids,cached,meta,ids,signature,dimensions)
        if meta.get('inputs_sha256')!=inputs_sha256:raise ValueError('Checkpoint input identity differs')
        start=len(cached_ids);vectors[:start]=cached
        if artifact==final:
            if start!=len(ids):raise ValueError('Incomplete final embedding index')
            if validate_source:validate_source()
            meta['index_sha256']=sha256_file(final)
            _manifest(manifest,meta)
            return ids,vectors,meta,True
    started=time.perf_counter();meta['resumed_documents']=start
    for pos in range(start,len(ids),batch_size):
        values,audit=model.encode(items[pos:pos+batch_size],role='document')
        done=pos+len(audit)
        if done!=min(pos+batch_size,len(ids)):raise ValueError('Encoder returned incomplete batch audit')
        vectors[pos:done]=values;meta['token_audit']+=audit;meta['batch_stats'].append(dict(model.stats))
        meta['documents']=done;meta['seconds_this_execution']=time.perf_counter()-started
        _validate(ids[:done],vectors[:done],meta,ids,signature,dimensions)
        _save(folder/f'checkpoint_{done:06d}.npz',ids[:done],vectors[:done],meta)
        print(f'Indexed {done}/{len(ids)}',flush=True)
    if validate_source:validate_source()
    meta['seconds_this_execution']=time.perf_counter()-started
    _save(final,ids,vectors,meta)
    meta['index_sha256']=sha256_file(final)
    if manifest.exists():raise ValueError('Orphan manifest retained; inspect before continuing')
    _manifest(manifest,meta)
    return ids,vectors,meta,False
