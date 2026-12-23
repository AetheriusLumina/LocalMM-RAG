"""Plan, verify or provision the pinned V4 models in a private Windows instance."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener, urlopen
import uuid

HERE = Path(__file__).resolve().parent
ROOT = next(folder for folder in HERE.parents if (folder / 'src/localmm_rag/model_integrity.py').is_file())
sys.path.insert(0, str(ROOT / 'src'))
from localmm_rag.model_integrity import PINNED_FILES, REPO_ID, REVISION, validate_reranker_directory

LOOPBACK = build_opener(ProxyHandler({}))


def load_lock():
    return json.loads((HERE / 'models.lock.json').read_text(encoding='utf-8'))


def prepare_plan(data_root, embedding_port, generation_port):
    root = Path(data_root).resolve()
    if (os.name == 'nt' and (not root.drive or root.drive.startswith('\\'))
            or root == Path(root.anchor) or root.is_relative_to(ROOT)):
        raise ValueError('Choose a private data folder on a local drive outside the repository')
    if any(not 1025 <= port <= 65535 for port in (embedding_port, generation_port)) or embedding_port == generation_port:
        raise ValueError('Use separate ports in the range 1025–65535')
    lock = load_lock()
    model_root = root / 'models'
    reranker = model_root / 'reranker' / REVISION
    for path in (model_root, model_root / 'ollama/embedding', model_root / 'ollama/generation', reranker):
        if path.resolve() != path:
            raise ValueError('A model directory is redirected inside or outside the private data folder')
    project = 'localmm-v4-' + hashlib.sha256(os.fsencode(os.path.normcase(root))).hexdigest()[:12]
    return {
        'data_root': str(root),
        'reranker_path': str(reranker),
        'embedding_api': f'http://127.0.0.1:{embedding_port}',
        'generation_api': f'http://127.0.0.1:{generation_port}',
        'compose': ['docker', 'compose', '--project-name', project, '-f', str(HERE / 'compose.models.yaml')],
        'compose_env': {
            'LOCALMM_MODEL_ROOT': model_root.as_posix(),
            'LOCALMM_OLLAMA_IMAGE': lock['ollama_image'],
            'LOCALMM_EMBEDDING_PORT': str(embedding_port),
            'LOCALMM_GENERATION_PORT': str(generation_port),
        },
        'models': {'embedding': lock['embedding'], 'generation': lock['generation'],
                   'reranker': {'repo_id': REPO_ID, 'revision': REVISION}},
    }


def api_json(port, route, data=None, *, timeout=6):
    payload = json.dumps(data).encode('utf-8') if data is not None else None
    request = Request(f'http://127.0.0.1:{port}{route}', data=payload,
                      headers={'Content-Type': 'application/json'})
    with LOOPBACK.open(request, timeout=timeout) as response:
        return json.load(response)


def has_model(port, model):
    rows = api_json(port, '/api/tags')['models']
    for row in rows:
        if row['name'] == model['tag']:
            if row['digest'].removeprefix('sha256:') != model['digest']:
                raise ValueError(f"Installed {model['tag']} digest differs from the V4 lock on port {port}")
            return True
    return False


def read_manifest(tag):
    name, version = tag.split(':', 1)
    url = f'https://registry.ollama.ai/v2/library/{name}/manifests/{version}'
    with urlopen(url, timeout=20) as response:
        return response.read(65536)


def pull_model(port, model):
    # A tag can move. Check the official manifest before pulling and verify
    # the installed model afterwards, including the case of a concurrent move.
    tag = model['tag']
    if hashlib.sha256(read_manifest(tag)).hexdigest() != model['digest']:
        raise ValueError(f'Upstream {tag} digest differs from the V4 lock. Use a verified cache.')
    print(f'Pulling {tag} into the project service on port {port}', flush=True)
    result = api_json(port, '/api/pull', {'model': tag, 'stream': False}, timeout=7200)
    if result.get('status') != 'success' or not has_model(port, model):
        raise RuntimeError(f'Pull did not deliver the locked {tag}')


def fetch_reranker(destination):
    # Keep failed transfers available for inspection. Only a verified complete
    # directory is renamed into the path consumed by the backend.
    staging = destination.with_name('.download-' + uuid.uuid4().hex)
    staging.mkdir(parents=True, exist_ok=False)
    for name, expected in PINNED_FILES.items():
        url = f'https://huggingface.co/{REPO_ID}/resolve/{REVISION}/{name}'
        print(f'Downloading {name}', flush=True)
        with urlopen(url, timeout=90) as response, (staging / name).open('xb') as target:
            remaining = expected['size']
            while remaining:
                chunk = response.read(min(1048576, remaining))
                if not chunk:
                    raise OSError(f'Incomplete pinned file: {name}')
                target.write(chunk)
                remaining -= len(chunk)
            if response.read(1):
                raise ValueError(f'Pinned file is larger than expected: {name}')
    validate_reranker_directory(staging)
    if destination.exists():
        raise FileExistsError(f'Reranker path appeared during download: {destination}')
    staging.rename(destination)


def compose_up(plan, fetch):
    # The bind mounts and selected ports apply only to this Compose project.
    context = os.environ.get('DOCKER_CONTEXT')
    endpoint = None if context else os.environ.get('DOCKER_HOST')
    if not endpoint:
        endpoint = subprocess.check_output(
            ['docker', 'context', 'inspect', *([context] if context else []),
             '--format', '{{.Endpoints.docker.Host}}'], text=True).strip()
    if not endpoint.startswith('npipe://'):
        raise ValueError('Use a local Windows Docker Desktop context')
    for role in ('embedding', 'generation'):
        (Path(plan['compose_env']['LOCALMM_MODEL_ROOT']) / 'ollama' / role).mkdir(parents=True, exist_ok=True)
    env = {**os.environ, **plan['compose_env']}
    subprocess.run([*plan['compose'], 'up', '-d', '--pull', 'missing' if fetch else 'never'],
                   env=env, check=True)
    for role in ('embedding', 'generation'):
        port = int(plan['compose_env'][f'LOCALMM_{role.upper()}_PORT'])
        binding = subprocess.check_output([*plan['compose'], 'port', role, '11434'], env=env, text=True).strip()
        if binding != f'127.0.0.1:{port}':
            raise RuntimeError(f'Unexpected Compose port binding for {role}')
        deadline = time.monotonic() + 35
        while True:
            try:
                api_json(port, '/api/tags', timeout=2)
                break
            except (URLError, OSError):
                if time.monotonic() >= deadline:
                    raise TimeoutError(f'Ollama {role} is not ready on port {port}') from None
                time.sleep(.5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-root', required=True, type=Path)
    parser.add_argument('--embedding-port', type=int, default=12435)
    parser.add_argument('--generation-port', type=int, default=12436)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--start', action='store_true', help='Start this instance’s two Ollama services')
    mode.add_argument('--verify-running', action='store_true', help='Read and verify existing services')
    parser.add_argument('--fetch-missing', action='store_true', help='Allow downloads into the private instance')
    parser.add_argument('--reranker-path', type=Path, help='Existing pinned reranker for verification only')
    args = parser.parse_args()
    if args.fetch_missing and not args.start:
        parser.error('--fetch-missing requires --start')
    if args.reranker_path is not None and not args.verify_running:
        parser.error('--reranker-path requires --verify-running')
    try:
        plan = prepare_plan(args.data_root, args.embedding_port, args.generation_port)
        if not (args.start or args.verify_running):
            print(json.dumps(plan, indent=2, ensure_ascii=False))
            return
        reranker = args.reranker_path or Path(plan['reranker_path'])
        reranker_ready = reranker.exists() or not args.fetch_missing
        if reranker_ready:
            validate_reranker_directory(reranker)
        if args.start:
            compose_up(plan, args.fetch_missing)
        for role, port in (('embedding', args.embedding_port), ('generation', args.generation_port)):
            model = plan['models'][role]
            if not has_model(port, model):
                if not args.fetch_missing:
                    raise ValueError(f"Missing locked {model['tag']} on port {port}")
                pull_model(port, model)
        if not reranker_ready:
            if not reranker.exists():
                fetch_reranker(reranker)
            else:
                validate_reranker_directory(reranker)
        plan.update(status='verified', reranker_path=str(reranker.resolve()))
        print(json.dumps(plan, indent=2, ensure_ascii=False))
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(1, f'LocalMM-RAG model preparation failed: {error}\n')


if __name__ == '__main__':
    main()
