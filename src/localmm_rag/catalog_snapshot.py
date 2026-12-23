"""Version-bound official model metadata, copied only into a new private job.

No credentials, networking or CLI execution here. A stale/damaged bundle simply
omits the optimization. It never causes a second inference attempt or substitutes
a model. The metadata's scientific/behavioral equivalence needs separate tests.
"""
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import re

from .cancellation import checkpoint

MAX_AGE_SECONDS=48*60*60
FIELDS={'schema','cli_version','cli_sha256','source_cache_sha256','fetched_at',
        'catalog_file','catalog_sha256','models_sha256'}

class _Unavailable(ValueError):pass

def _sha(path):
    # The existing CLI is large; hash in bounded chunks with cancel checkpoints.
    if path.stat().st_size>512*1024*1024:raise ValueError('Oversized CLI/catalog input')
    digest=hashlib.sha256()
    with path.open('rb') as stream:
        for part in iter(lambda:stream.read(1048576),b''):
            checkpoint();digest.update(part)
    return digest.hexdigest()

def _bytes(path):
    with path.open('rb') as stream:content=stream.read(4*1024*1024+1)
    if len(content)>4*1024*1024:raise ValueError('Oversized catalog input')
    return content

def _read(path):
    return json.loads(_bytes(path).decode('utf-8'))

def _date(value):
    if not isinstance(value,str) or len(value)>64:raise ValueError('Invalid source date')
    # The official cache can use nanoseconds; datetime on Python3.10 uses us.
    value=re.sub(r'(\.\d{6})\d+',r'\1',value).replace('Z','+00:00')
    result=datetime.fromisoformat(value)
    if result.tzinfo is None or result.utcoffset() is None:raise ValueError('Source date requires timezone')
    return result.astimezone(timezone.utc)

def _models(value):
    if not isinstance(value,list) or not 1<=len(value)<=128:raise ValueError('Invalid official model array')
    slugs=[]
    for model in value:
        if (not isinstance(model,dict) or not isinstance(model.get('slug'),str)
                or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,99}',model['slug'])):
            raise ValueError('Invalid model identity')
        slugs.append(model['slug'])
    if len(set(slugs))!=len(slugs):raise ValueError('Ambiguous model identity')
    return value

def _model_sha(models):
    return hashlib.sha256(json.dumps(models,sort_keys=True,ensure_ascii=False).encode('utf-8')).hexdigest()

def create_catalog_bundle(cache_path,cli_path,cli_version,out_dir):
    """Operator must obtain cli_version from this exact CLI before preparing.

    Only the untouched models array leaves the original cache. Subsequent use
    binds to the executable hash, not a guessed version or the caller's choice.
    """
    cache_path,cli_path,out_dir=Path(cache_path),Path(cli_path),Path(out_dir)
    # A concurrent official cache refresh must not give old parsed models the
    # fingerprint of a newer, different cache file.
    content=_bytes(cache_path)
    raw=json.loads(content.decode('utf-8'))
    if (not isinstance(raw,dict) or not isinstance(cli_version,str)
            or not re.fullmatch(r'\d+\.\d+\.\d+(?:-[A-Za-z0-9.-]+)?',cli_version)
            or raw.get('client_version')!=cli_version):raise ValueError('Cache/client version mismatch')
    models=_models(raw.get('models'));_date(raw.get('fetched_at'))
    cli_sha=_sha(cli_path);source_sha=hashlib.sha256(content).hexdigest()
    out_dir.mkdir(parents=True,exist_ok=False)
    catalog=out_dir/'catalog.json'
    with catalog.open('x',encoding='utf-8') as stream:json.dump({'models':models},stream,ensure_ascii=False)
    manifest={'schema':'localmm-rag.codex-catalog.v1','cli_version':cli_version,'cli_sha256':cli_sha,
        'source_cache_sha256':source_sha,'fetched_at':raw['fetched_at'],'catalog_file':'catalog.json',
        'catalog_sha256':_sha(catalog),'models_sha256':_model_sha(models)}
    target=out_dir/'manifest.json'
    with target.open('x',encoding='utf-8') as stream:json.dump(manifest,stream,ensure_ascii=False,indent=2)
    return target

def snapshot_catalog(bundle_path,cli_path,job,choice,now=None):
    """Return (private copy or None, audit); cancellation always propagates."""
    audit={'requested':True,'applied':False,'reason':'unavailable'}
    try:
        checkpoint();bundle_path,cli_path,job=Path(bundle_path),Path(cli_path),Path(job)
        manifest=_read(bundle_path)
        if (not isinstance(manifest,dict) or set(manifest)!=FIELDS
                or manifest['schema']!='localmm-rag.codex-catalog.v1'
                or manifest['catalog_file']!='catalog.json'):raise _Unavailable('invalid_bundle')
        age=((now or datetime.now(timezone.utc))-_date(manifest['fetched_at'])).total_seconds()
        if age < -300 or age>MAX_AGE_SECONDS:raise _Unavailable('source_expired_or_future')
        if _sha(cli_path)!=manifest['cli_sha256']:raise _Unavailable('cli_changed')
        catalog=bundle_path.parent/'catalog.json'
        if catalog.is_symlink() or _sha(catalog)!=manifest['catalog_sha256']:raise _Unavailable('catalog_changed')
        raw=_read(catalog)
        if not isinstance(raw,dict) or set(raw)!={'models'}:raise _Unavailable('invalid_catalog')
        models=_models(raw['models'])
        if _model_sha(models)!=manifest['models_sha256']:raise _Unavailable('catalog_changed')
        selected=next((m for m in models if m['slug']==choice['model']),None)
        levels=selected.get('supported_reasoning_levels',[]) if selected else []
        if (not isinstance(levels,list) or choice['reasoning_effort'] not in
                [r.get('effort') for r in levels if isinstance(r,dict)]):raise _Unavailable('choice_unavailable')
        content=catalog.read_bytes();checkpoint()
        if hashlib.sha256(content).hexdigest()!=manifest['catalog_sha256']:raise _Unavailable('catalog_changed')
        target=job/'model_catalog.json'
        with target.open('xb') as stream:stream.write(content)
        if _sha(target)!=manifest['catalog_sha256']:raise _Unavailable('copy_changed')
        audit.update(applied=True,reason='version_bound_snapshot',cli_version=manifest['cli_version'],
            cli_sha256=manifest['cli_sha256'],catalog_sha256=manifest['catalog_sha256'],
            models_sha256=manifest['models_sha256'],source_age_seconds=age,
            selected_metadata_sha256=hashlib.sha256(json.dumps(selected,sort_keys=True,ensure_ascii=False).encode()).hexdigest())
        return target,audit
    except _Unavailable as error:audit['reason']=str(error)
    except (OSError,ValueError,TypeError,KeyError,UnicodeError,OverflowError,RecursionError):pass
    return None,audit
