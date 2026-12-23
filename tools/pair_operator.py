"""Pair a private backend root with exactly one signed-in Dify account."""
import argparse
import json
import os
import secrets
import uuid
from pathlib import Path


def pair(root,account):
    owner=str(uuid.UUID(account))
    repo=Path(__file__).resolve().parents[1]
    root=Path(root).absolute()
    if root.resolve()!=root or root.is_relative_to(repo) or root==Path(root.anchor):
        raise ValueError('Use a separate private data directory outside the source tree.')
    root.mkdir(exist_ok=True,parents=True)
    path=root/'operator.json'
    # Never overwrite an existing key or print it to the terminal.
    with os.fdopen(os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),'w',encoding='utf8') as f:
        json.dump({'owner':owner,'key':secrets.token_hex(32)},f)
    print('Paired. Mount operator.json read-only in the Web service. Keep it private.')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('data_root',type=Path)
    p.add_argument('account',help='Dify user ID, not the app ID')
    args=p.parse_args()
    pair(args.data_root,args.account)
