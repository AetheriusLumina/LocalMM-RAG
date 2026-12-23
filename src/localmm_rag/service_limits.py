"""Display-only service metadata. Never purchases, consumes credits or infers."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import math
import time
from .indexing import api_json


def _number(value, integer=False):
    if value is None: return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise ValueError('Invalid service quota value')
    if integer and (not isinstance(value, int)):
        raise ValueError('Service limit must be an integer')
    return value


def codex_limits(raw):
    if not isinstance(raw, dict): raise ValueError('Invalid Codex quota response')
    # An explicit empty multi-bucket response is authoritative, not a fallback.
    buckets = raw.get('rateLimitsByLimitId')
    if buckets is None:
        legacy = raw.get('rateLimits')
        buckets = {'codex': legacy} if legacy is not None else {}
    if not isinstance(buckets, dict): raise ValueError('Invalid Codex quota buckets')
    windows = []
    for bucket_id, bucket in buckets.items():
        if bucket is None: continue
        if not isinstance(bucket, dict): raise ValueError('Invalid Codex quota bucket')
        name = bucket.get('limitName') or bucket_id
        if not isinstance(name, str) or len(name) > 160: raise ValueError('Invalid limit label')
        for field in ('primary', 'secondary'):
            window = bucket.get(field)
            if window is None: continue
            if not isinstance(window, dict): raise ValueError('Invalid quota window')
            used = _number(window.get('usedPercent'))
            windows.append({'label': name + ' / ' + field, 'used_percent': used,
                'remaining_percent': max(0, 100 - used) if used is not None else None,
                'resets_at': _number(window.get('resetsAt'), integer=True),
                'window_minutes': _number(window.get('windowDurationMins'), integer=True)})
    return {'id': 'codex', 'label': 'Codex', 'mode': 'cloud', 'status': 'available', 'windows': windows,
            'limits': {}, 'message': '账号共享额度；未知字段不代表零使用或无限额度。'}


def mineru_limits(raw):
    if not isinstance(raw, dict) or not isinstance(raw.get('limits'), dict): raise ValueError('Invalid MinerU usage response')
    limits = {key: _number(raw['limits'][key], integer=True) for key in (
        'max_file_size_bytes', 'max_pages_per_file', 'max_files_per_job', 'max_concurrent_jobs') if key in raw['limits']}
    return {'id': 'mineru', 'label': 'MinerU', 'mode': 'local', 'status': 'available', 'windows': [],
            'limits': limits, 'message': '本地解析服务；此接口未提供每日配额，以下为服务实际返回的限制。'}


def collect_service_limits(catalog, mineru_api='http://127.0.0.1:8000'):
    """Read providers independently; private upstream errors never reach the UI."""
    def codex():
        if catalog is None:
            return {'id':'codex','label':'Codex','mode':'cloud','status':'unavailable',
                    'windows':[],'limits':{},'message':'当前独立后端未配置 Codex。'}
        return catalog.read_limits()
    # Keep metadata reads below the browser proxy timeout; no model inference.
    def mineru(): return mineru_limits(api_json(mineru_api.rstrip('/') + '/v1/usage', deadline=time.monotonic() + 10))
    services = []
    with ThreadPoolExecutor(max_workers=2) as executor:
        pending = [('codex', 'Codex', 'cloud', executor.submit(codex)),
                   ('mineru', 'MinerU', 'local', executor.submit(mineru))]
        for sid, label, mode, future in pending:
            try: value = future.result()
            except (ValueError, RuntimeError, OSError, TimeoutError):
                value = {'id': sid, 'label': label, 'mode': mode, 'status': 'unavailable',
                         'windows': [], 'limits': {}, 'message': '暂时无法读取服务限制，请稍后刷新。'}
            value.setdefault('updated_at', datetime.now(timezone.utc).isoformat())
            services.append(value)
    return {'updated_at': datetime.now(timezone.utc).isoformat(), 'services': services}
