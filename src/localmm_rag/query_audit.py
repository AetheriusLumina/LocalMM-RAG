"""Retain complete private query scores for library-only software runs.

TopK is an answer budget, never a reason to discard experiment vectors/scores.
This production wrapper replaces the private experiment-only audit dependency
for the new bootstrap path. Original data and failed checkpoints stay private.
"""
from pathlib import Path
import uuid

from .engine import RagEngine
from .indexing import sha256_file,tokenize,write_json
from .retrieval import vector_ranking


class RetainedLibraryEngine(RagEngine):
    def _save_query_audit(self,query,result):
        books=[]
        for profile,index in self.index.members:
            row={'book_id':profile['book_id'],'version':profile['version'],
                 'source_sha256':profile['source_sha256'],'corpus_sha256':index.source_sha,
                 'dense_manifest':index.manifest,'query_embedding_completed':query in index.query_cache}
            if query in index.query_cache:
                vector=index.query_cache[query]
                # Keep the actual provider vector, without recomputing it.
                row['query_vector']=vector.tolist() if hasattr(vector,'tolist') else list(vector)
                row['dense_all_scores']=vector_ranking(index.ids,index.vectors,vector,len(index.ids))
                scores=index.bm.get_scores(tokenize(query))
                order=sorted(range(len(scores)),key=lambda i:(-float(scores[i]),index.bm_ids[i]))
                row['bm25_all_scores']=[{'chunk_id':index.bm_ids[i],'score':float(scores[i])} for i in order]
            books.append(row)
        folder=Path(self.work_root)/'workspace/data/rag/private_query_audits'
        folder.mkdir(parents=True,exist_ok=True)
        path=folder/(uuid.uuid4().hex+'.json')
        write_json(path,{'query':query,'books':books,'retrieval_completed':result is not None,
            'scope':'private complete cached query vectors and full source scores; no correctness claim'})
        return {'status':'complete' if result is not None else 'failed_checkpoint',
                'path':str(path),'sha256':sha256_file(path)}

    def retrieve(self,query,deadline=None):
        try:
            result=super().retrieve(query,deadline=deadline)
        except BaseException as error:
            try:error.query_audit=self._save_query_audit(query,None)
            except Exception as audit_error:error.query_audit_error=type(audit_error).__name__+': '+str(audit_error)
            raise
        # Failure to retain an experiment is visible rather than silently
        # declaring a fully recorded answer. The original call is not retried.
        result['private_raw_query_audit']=self._save_query_audit(query,result)
        return result
