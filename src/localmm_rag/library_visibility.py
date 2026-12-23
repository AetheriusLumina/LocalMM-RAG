"""Explicit UI-only engineering archive policy; source registry stays intact."""
import json
from pathlib import Path
import re
from .library_store import _contained

def visible_library_records(root, books, tasks):
    if root is None: return books, tasks
    path = _contained(Path(root), 'user-hidden-uploads.json')
    if not path.exists(): return books, tasks
    raw = path.read_bytes()
    if len(raw) > 32768: raise ValueError('Visibility policy too large')
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result: raise ValueError('Duplicate visibility policy field')
            result[key] = value
        return result
    policy = json.loads(raw.decode('utf-8'), object_pairs_hook=unique)
    if (not isinstance(policy, dict) or set(policy) != {'schema_version', 'hidden_upload_ids'}
            or policy['schema_version'] != 'localmm-rag.ui-hidden.v1'
            or not isinstance(policy['hidden_upload_ids'], list)
            or any(not isinstance(v, str) or not re.fullmatch(r'[0-9a-f]{32}', v) for v in policy['hidden_upload_ids'])
            or len(set(policy['hidden_upload_ids'])) != len(policy['hidden_upload_ids'])):
        raise ValueError('Invalid visibility policy')
    hidden = set(policy['hidden_upload_ids'])
    if any(b.get('upload_id') in hidden and b.get('default_search_enabled', True) for b in books):
        raise ValueError('Hidden engineering version must already be excluded from default search')
    return ([b for b in books if b.get('upload_id') not in hidden],
            [t for t in tasks if t.get('upload_id') not in hidden])
