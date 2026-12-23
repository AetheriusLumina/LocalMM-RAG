"""Start with user data empty; bind only explicitly selected ready book versions.

Model clients and tokenizer files are configured independently from books.
This mode does not copy a legacy corpus, annotations or private PDF, nor does it
download dependencies/models. The usual BookRuntime supplies verified data.
"""
from importlib import metadata
import ipaddress
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

from .codex_fallback import CodexFallback
from .codex_catalog import CodexCatalog
from .engine import RagEngine
from .generation import LocalGenerator
from .indexing import sha256_file
from .rerank import LocalReranker
from .model_integrity import validate_reranker_directory
from .query_audit import RetainedLibraryEngine


def _loopback_api(value):
    if not isinstance(value,str):raise ValueError('Local model API must be a URL')
    parts=urlsplit(value)
    try:
        loopback=parts.hostname=='localhost' or ipaddress.ip_address(parts.hostname or '').is_loopback
        port=parts.port
    except ValueError:
        loopback=False;port=None
    if (parts.scheme!='http' or not loopback or port is None
            or parts.username or parts.password or parts.query or parts.fragment or parts.path not in ('','/')):
        raise ValueError('Model API must be an explicit HTTP loopback port without credentials/path')
    return value.rstrip('/')


def create_library_engine(work_root, *, reranker_path, model='qwen3.5:9b',
                          generation_api='http://127.0.0.1:11436',
                          embedding_api='http://127.0.0.1:11435',
                          time_budget=420, keep_alive='15m',rescue_navigation=True,codex_retrieval_mode='legacy',scientific_review=False,codex_catalog_bundle=None,direct_uploaded_images=False,codex_runtime=None):
    """Reuse the production per-book binding with no default source material."""
    if codex_retrieval_mode not in ('legacy','bounded_v1'):raise ValueError('Invalid Codex retrieval mode')
    if type(scientific_review) is not bool:raise ValueError('Invalid scientific review flag')
    if type(direct_uploaded_images) is not bool:raise ValueError('Invalid direct uploaded images flag')
    if codex_catalog_bundle is not None:
        raise ValueError('The independent library uses only a live operator Codex catalog')
    if type(time_budget) is not int or not 30<=time_budget<=540:
        raise ValueError('Invalid request time budget')
    generation_api=_loopback_api(generation_api)
    embedding_api=_loopback_api(embedding_api)
    if not reranker_path:raise ValueError('An existing local reranker directory is required')
    reranker_identity=validate_reranker_directory(reranker_path)
    engine=RetainedLibraryEngine.__new__(RetainedLibraryEngine)
    engine.work_root=Path(work_root).resolve()
    engine.time_budget=time_budget;engine.library_only=True
    engine.use_planner=False;engine.rescue_navigation=rescue_navigation
    engine.codex_retrieval_mode=codex_retrieval_mode
    engine.scientific_review=scientific_review
    engine.source_review_enabled=True
    engine.direct_uploaded_images=direct_uploaded_images
    engine.navigation=None;engine.book_navigation={};engine.book_profiles={}
    engine.book=None;engine.pdf=None;engine.pdf_sha=None
    engine.assets={};engine.asset_by_path={};engine.annotations={};engine.references={}
    engine.index=SimpleNamespace(api=embedding_api,chunks={},source_sha=None)
    import jieba
    cache=engine.work_root/'workspace/cache/retrieval/jieba'
    cache.mkdir(parents=True,exist_ok=True);jieba.dt.tmp_dir=str(cache)
    engine.generator=LocalGenerator(api=generation_api,model=model,keep_alive=keep_alive)
    engine.reranker=LocalReranker(Path(reranker_path),max_length=4096,batch_size=4)
    catalog=CodexCatalog(engine.work_root,runtime=codex_runtime) if codex_runtime is not None else None
    engine.fallback=(CodexFallback(engine.work_root,timeout=max(150,time_budget),catalog=catalog)
                     if catalog is not None else None)
    engine.trace_dir=engine.work_root/'workspace/data/rag/traces'
    engine.trace_dir.mkdir(parents=True,exist_ok=True)
    engine.runtime_identity={'bootstrap_mode':'empty_library_no_default_book','codex_retrieval_mode':codex_retrieval_mode,
        'scientific_review':scientific_review,'source_review_policy':'cited_text_support_v1',
        'direct_uploaded_images':direct_uploaded_images,
        'codex_catalog_snapshot_requested':codex_catalog_bundle is not None,
        'explicit_codex_runtime':codex_runtime is not None,
        'generation_runtime':{'local_model':model,'api':generation_api,'keep_alive':keep_alive,
                              'time_budget_seconds':time_budget,'local_answer_contract':'claims_status_v2'},
        'embedding_runtime':{'api':embedding_api,'identity_policy':'selected index verifies manifest model digest/options'},
        'reranker_options':{'model_path':str(Path(reranker_path).resolve()),'max_length':4096,'batch_size':4},
        'reranker_identity':reranker_identity,
        'selected_books':[], 'rescue_navigation':{'enabled':rescue_navigation,'page_limit':3},
        'packages':{p:metadata.version(p) for p in ('torch','transformers','numpy','jieba','rank-bm25')},
        'code_sha256':{p.name:sha256_file(p) for p in Path(__file__).parent.glob('*.py')}}
    return engine
