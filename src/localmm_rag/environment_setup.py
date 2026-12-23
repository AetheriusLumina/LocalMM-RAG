"""Create a new, hash-locked Windows Python3.10 backend environment.

Run this source file with Python3.10. It does not start services, download
models, alter an existing venv, or change system pip/PowerShell configuration.
"""
import argparse
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import uuid

def build_plan(repository,env_path,cache_path,*,wheelhouse=None,offline=False):
    """Validate destinations and produce commands without changing any files."""
    root=Path(repository).resolve();env=Path(env_path).resolve();cache=Path(cache_path).resolve()
    if env.exists():raise ValueError('Target environment already exists; choose a new directory')
    if offline and (wheelhouse is None or not Path(wheelhouse).is_dir()):
        raise ValueError('Offline rebuild requires an existing wheelhouse')
    for path in (env,cache):
        if path==root or any(path.is_relative_to(root/name) for name in ('src','tests','tools','requirements','deploy')):
            raise ValueError('Environment/cache cannot be inside source directories')
        if path.is_relative_to(Path(sys.prefix).resolve()) or path.is_relative_to(Path(sys.base_prefix).resolve()):
            raise ValueError('Environment/cache cannot be inside the invoking Python installation')
        if any((p/'pyvenv.cfg').is_file() or (p/'conda-meta').is_dir() for p in path.parents):
            raise ValueError('Target is nested inside an existing environment')
    if env==cache or env.is_relative_to(cache) or cache.is_relative_to(env):
        raise ValueError('Environment and cache must be separate directories')
    marker=cache/'.localmm-cache-owner.json'
    if cache.exists() and any(cache.iterdir()):
        if not marker.is_file() or json.loads(marker.read_text(encoding='utf-8')).get('repository')!=str(root):
            raise ValueError('Existing cache is not owned by this project')
    requirements=root/'requirements'
    bootstrap=requirements/'bootstrap.lock';runtime=requirements/'backend-windows-cp310-cu128.lock'
    versions=requirements/'backend-windows-cp310-cu128.versions.json'
    auditor=root/'src/localmm_rag/environment_audit.py'
    if not all(p.is_file() for p in (bootstrap,runtime,versions,auditor)):
        raise ValueError('Repository is missing required locks or audit source')
    python=env/'Scripts/python.exe'
    pip=[str(python),'-I','-B','-m','pip','--isolated','--disable-pip-version-check',
         '--cache-dir',str(cache/'pip'),'--timeout','120','--retries','2','install',
         '--no-deps','--require-hashes','--no-build-isolation']
    sources=['--no-index','--find-links',str(Path(wheelhouse).resolve())] if offline else [
        '--index-url','https://pypi.org/simple','--extra-index-url','https://download.pytorch.org/whl/cu128']
    return [
        {'name':'create','command':[sys._base_executable,'-I','-B','-m','venv','--copies',str(env)]},
        {'name':'bootstrap','command':pip+sources+['--force-reinstall','-r',str(bootstrap)]},
        {'name':'runtime','command':pip+sources+['-r',str(runtime)]},
        {'name':'pip_check','command':[str(python),'-I','-B','-m','pip','check']},
        {'name':'audit','command':[str(python),'-I','-B',str(auditor),'--versions',str(versions),
                                   '--output',str(env/'LOCALMM_ENVIRONMENT_AUDIT.json')]},
    ]

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env',type=Path,help='New directory, default repository/.local/venv')
    parser.add_argument('--cache',type=Path,help='Dedicated directory, default repository/.local/cache')
    parser.add_argument('--wheelhouse',type=Path,help='Verified wheelhouse for offline rebuild')
    parser.add_argument('--offline',action='store_true');parser.add_argument('--dry-run',action='store_true')
    args=parser.parse_args();root=Path(__file__).resolve().parents[2]
    env=(args.env or root/'.local/venv').resolve();cache=(args.cache or root/'.local/cache').resolve()
    plan=build_plan(root,env,cache,wheelhouse=args.wheelhouse,offline=args.offline)
    if args.dry_run:
        print(json.dumps(plan,ensure_ascii=False,indent=2));return 0
    if sys.platform!='win32' or sys.version_info[:2]!=(3,10) or struct.calcsize('P')!=8:
        raise ValueError('This lock is tested only on Windows x64 CPython3.10; no cross-platform claim')
    cache.mkdir(parents=True,exist_ok=True)
    marker=cache/'.localmm-cache-owner.json'
    if not marker.exists():marker.write_text(json.dumps({'repository':str(root)}),encoding='utf-8')
    for name in ('pip','temp','huggingface','torch','cuda','inductor'):(cache/name).mkdir(exist_ok=True)
    evidence=cache/'rebuilds'/uuid.uuid4().hex;evidence.mkdir(parents=True,exist_ok=False)
    environment=os.environ.copy()
    for key in list(environment):
        if key.upper().startswith('PIP_') or key in ('PYTHONPATH','PYTHONHOME'):environment.pop(key,None)
    environment.update(PYTHONNOUSERSITE='1',PYTHONDONTWRITEBYTECODE='1',PYTHONIOENCODING='utf-8',
        # In pinned pip23, --isolated alone still loads global/PIP_CONFIG_FILE
        # settings. The null config explicitly disables all such files.
        PIP_CONFIG_FILE=os.devnull,VIRTUAL_ENV=str(env),
        TEMP=str(cache/'temp'),TMP=str(cache/'temp'),TMPDIR=str(cache/'temp'),
        HF_HOME=str(cache/'huggingface'),HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',
        TORCH_HOME=str(cache/'torch'),CUDA_CACHE_PATH=str(cache/'cuda'),
        TORCHINDUCTOR_CACHE_DIR=str(cache/'inductor'),SOURCE_DATE_EPOCH='1704067200')
    report={'created_at':datetime.now(timezone.utc).isoformat(),'python':sys.version,'offline':args.offline,'steps':[]}
    for row in plan:
        print('LocalMM-RAG rebuild: '+row['name'],flush=True)
        with (evidence/(row['name']+'.stdout.log')).open('xb') as stdout,(evidence/(row['name']+'.stderr.log')).open('xb') as stderr:
            process=subprocess.run(row['command'],cwd=root,env=environment,stdout=stdout,stderr=stderr)
        report['steps'].append({**row,'returncode':process.returncode})
        (evidence/'RESULT.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        if process.returncode:raise RuntimeError(f'Rebuild failed at {row["name"]}; evidence: {evidence}')
    print('Dependency rebuild and isolation audit passed; evidence: '+str(evidence),flush=True)
    return 0

if __name__=='__main__':raise SystemExit(main())
