"""CPU-only integrity check for the supported pinned Qwen reranker directory.

Digests are from the official fixed Hugging Face revision file metadata:
https://huggingface.co/api/models/Qwen/Qwen3-Reranker-0.6B/revision/e61197ed45024b0ed8a2d74b80b4d909f1255473?blobs=true
Large LFS objects use SHA256; small files use the official Git blob identity
(SHA1 of the Git header plus content). No network/download is done at startup.
"""
import hashlib
import json
from pathlib import Path

REPO_ID='Qwen/Qwen3-Reranker-0.6B'
REVISION='e61197ed45024b0ed8a2d74b80b4d909f1255473'
PINNED_FILES={
 'model.safetensors':{'size':1191588280,'sha256':'27cd75a405b9c1b46b59abfd88aaa209e6fed2a1972cde9b70e7659537c5e65b'},
 'tokenizer.json':{'size':11422654,'sha256':'aeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4'},
 'config.json':{'size':727,'git_blob':'39784456e9de7a06590f8a4a38760ac1fb38d65e'},
 'tokenizer_config.json':{'size':9706,'git_blob':'7345216a0785dc7086e8c245b2a9d3896ce2b756'},
 'merges.txt':{'size':1671853,'git_blob':'31349551d90c7606f325fe0f11bbb8bd5fa0d7c7'},
 'vocab.json':{'size':2776833,'git_blob':'4783fe10ac3adce15ac8f358ef5462739852c569'},
}


def validate_reranker_directory(model_path):
    """Reject missing/replaced weights and compatible-but-wrong model files."""
    root=Path(model_path).resolve()
    verified={}
    for name,expected in PINNED_FILES.items():
        path=root/name
        if not path.is_file() or path.stat().st_size!=expected['size']:
            raise ValueError('Missing or wrong-size pinned reranker file: '+name)
        digest=hashlib.sha256() if 'sha256' in expected else hashlib.sha1()
        if 'git_blob' in expected:digest.update(f'blob {expected["size"]}\0'.encode('ascii'))
        # Stream the 1.19GB weights instead of allocating another model copy.
        with path.open('rb') as stream:
            for block in iter(lambda:stream.read(1024*1024),b''):digest.update(block)
        key='sha256' if 'sha256' in expected else 'git_blob'
        if digest.hexdigest()!=expected[key]:raise ValueError('Pinned reranker digest differs: '+name)
        verified[name]=dict(expected)
    config=json.loads((root/'config.json').read_text(encoding='utf-8'))
    if (config.get('model_type')!='qwen3' or config.get('architectures')!=['Qwen3ForCausalLM']
            or config.get('hidden_size')!=1024 or config.get('num_hidden_layers')!=28
            or config.get('vocab_size')!=151669):
        raise ValueError('Unsupported reranker architecture')
    download=root/'LOCALMM_DOWNLOAD.json'
    if download.is_file():
        provenance=json.loads(download.read_text(encoding='utf-8'))
        if provenance.get('repo_id')!=REPO_ID or provenance.get('revision')!=REVISION:
            raise ValueError('Reranker download record differs from pinned identity')
    return {'repo_id':REPO_ID,'revision':REVISION,'verified_files':verified,
            'identity_source':'official pinned file digests','weights_loaded_on_gpu':False}
