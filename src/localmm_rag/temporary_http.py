"""Authenticated Next-to-loopback routes for retained temporary documents."""
from dataclasses import dataclass
import mimetypes
import re
from urllib.parse import parse_qs, urlsplit

from .evidence import checked_asset_bytes
from .temporary_documents import actor, MAX_DOCUMENTS
from .library_store import MAX_UPLOAD_BYTES

@dataclass(frozen=True)
class DocumentBytes:
    content: bytes
    media_type: str
    filename: str | None = None

class TemporaryDocumentAPI:
    def __init__(self, service): self.service = service

    def dispatch(self, method, target, owner, body=b'', content_type='application/json'):
        try: actor(owner)
        except (ValueError, TypeError, AttributeError):
            return 401, {'error': 'Authenticated document owner required'}
        try:
            if not isinstance(target, str) or len(target) > 1600 or '\\' in target or any(ord(c) <= 32 for c in target):
                raise ValueError('Invalid target')
            parts = urlsplit(target)
            if parts.scheme or parts.netloc or parts.fragment or '%' in parts.path or '..' in parts.path:
                raise ValueError('Invalid target')
            path = parts.path
            if parts.query and not (method == 'POST' and path == '/temporary-documents'):
                raise ValueError('Unexpected query')
            if method == 'GET' and path == '/temporary-documents':
                return 200, {'limits': {'max_pdf_bytes': getattr(self.service,'max_upload_bytes',MAX_UPLOAD_BYTES), 'max_native_bytes': 32 * 1024 * 1024,
                    'max_documents': MAX_DOCUMENTS,
                    'supported_extensions': sorted(set(self.service.worker.ready_extensions) & {'pdf', 'docx', 'md'})}}
            if method == 'POST' and path == '/temporary-documents':
                query = parse_qs(parts.query, keep_blank_values=True, strict_parsing=True, errors='strict')
                if set(query) != {'filename'} or len(query['filename']) != 1: raise ValueError('Invalid filename')
                filename = query['filename'][0]
                if (not filename or len(filename) > 255 or any(c in filename for c in '/\\:')
                        or any(ord(c) < 32 for c in filename) or not body
                        or content_type.split(';', 1)[0] != 'application/octet-stream'):
                    raise ValueError('Invalid document')
                if len(body) > getattr(self.service,'max_upload_bytes',MAX_UPLOAD_BYTES): return 413, {'error': 'Temporary document too large'}
                return 201, {'document': self.service.upload(owner, filename, body)}
            match = re.fullmatch(r'/temporary-documents/([0-9a-f]{32})', path)
            if method == 'GET' and match:
                return 200, {'document': self.service.state(owner, match[1])}
            match = re.fullmatch(r'/temporary-contexts/([0-9a-f]{32})/(library/sources/([A-Za-z0-9._-]+)/([A-Za-z0-9._-]+)/(source\.pdf|source\.original)|assets/([0-9a-f]{64}))', path)
            if method == 'GET' and match:
                runtime = self.service.context_runtime(owner, match[1])
                if match[6]:
                    file = runtime.asset(match[6])
                    if file is None: raise KeyError('Asset not available')
                    return 200, DocumentBytes(checked_asset_bytes(file, match[6]), mimetypes.guess_type(file.name)[0] or 'application/octet-stream')
                if match[5] == 'source.pdf':
                    file, digest = runtime.source_pdf(match[3], match[4])
                    return 200, DocumentBytes(checked_asset_bytes(file, digest), 'application/pdf', 'source.pdf')
                file, digest, kind = runtime.source_original(match[3], match[4])
                return 200, DocumentBytes(checked_asset_bytes(file, digest), 'application/octet-stream', 'source.' + kind)
            raise ValueError('Invalid temporary document route')
        except KeyError:
            return 404, {'error': 'Temporary document or source not available'}
        except (ValueError, TypeError, UnicodeError, OSError):
            return 400, {'error': 'Temporary document unavailable, not ready, or source changed'}
