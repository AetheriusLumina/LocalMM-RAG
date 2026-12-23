"""Bounded PDF/opt-in native CSV ingestion with existing parsers and indexes.

The caller owns GPU scheduling and ready registration. This function only writes
a new attempt, retains failed work, and returns a fully fingerprinted candidate.
It never edits the legacy book, installs dependencies, or publishes a registry.
"""
from __future__ import annotations

from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path, PureWindowsPath
import re
import shutil
import stat
import struct
import subprocess
import sys
import time
import traceback
from urllib.error import HTTPError
import uuid
import zipfile
import zlib

from .corpus_v2 import build_corpus, audit_coverage, BODY_TYPES, VISUAL_TYPES, HEADING_TYPES, DECORATION_TYPES
from .indexing import sha256_file, write_json


class IngestionError(RuntimeError):
    """Stable code for the worker; private trace is preserved in the attempt."""
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, value)


def _relative_name(value):
    """Use portable relative member names; reject Windows aliases as well."""
    if not isinstance(value, str) or not value or '\x00' in value:
        raise IngestionError('unsafe_path', 'Empty or invalid artifact path')
    value = value.replace('\\', '/')
    parts = value.rstrip('/').split('/')
    if value.startswith('/') or PureWindowsPath(value).drive or any(
            p in ('', '.', '..') or p.endswith(('.', ' ')) or ':' in p or PureWindowsPath(p).is_reserved()
            for p in parts):
        raise IngestionError('unsafe_path', 'Artifact path is not portable and relative')
    return '/'.join(parts)


def _inside(root, relative):
    root = Path(root).resolve()
    target = (root / _relative_name(relative)).resolve()
    if target == root or not target.is_relative_to(root):
        raise IngestionError('unsafe_path', 'Artifact escapes its declared root')
    return target


def safe_extract_zip(archive, destination, *, max_members=10000,
                     max_total_bytes=512 * 1024 * 1024, max_file_bytes=128 * 1024 * 1024,
                     max_ratio=200):
    """Preflight every member before creating a fresh extraction directory.

    Bound advertised sizes and the streamed bytes; retain a partial extraction
    on CRC/I/O failure for diagnosis, but it can never be accepted as ready.
    """
    archive, destination = Path(archive), Path(destination)
    if destination.exists() or destination.is_symlink():
        raise FileExistsError('ZIP destination already exists')
    if archive.stat().st_size > max_total_bytes:
        raise IngestionError('unsafe_archive', 'ZIP exceeds the archive byte limit')
    with zipfile.ZipFile(archive) as z:
        members = z.infolist()
        if not members or len(members) > max_members:
            raise IngestionError('unsafe_archive', 'ZIP is empty or has too many members')
        seen, files, selected, total = set(), set(), [], 0
        for info in members:
            name = _relative_name(info.filename)
            key = name.casefold()
            mode = info.external_attr >> 16
            kind = stat.S_IFMT(mode)
            if (key in seen or info.flag_bits & 1 or stat.S_ISLNK(mode)
                    or kind not in (0, stat.S_IFREG, stat.S_IFDIR)
                    or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
                raise IngestionError('unsafe_archive', 'ZIP duplicate, encrypted, link or special member')
            seen.add(key)
            if not info.is_dir(): files.add(key)
            total += info.file_size
            if (info.file_size > max_file_bytes or total > max_total_bytes
                    or (info.file_size and info.file_size / max(info.compress_size, 1) > max_ratio)):
                raise IngestionError('unsafe_archive', 'ZIP expansion limit exceeded')
            selected.append((info, name))
        for _, name in selected:
            ancestors = name.casefold().split('/')[:-1]
            if any('/'.join(ancestors[:n]) in files for n in range(1, len(ancestors) + 1)):
                raise IngestionError('unsafe_archive', 'ZIP file/directory collision')
        destination.mkdir(parents=True, exist_ok=False)
        written = 0
        for info, name in selected:
            target = _inside(destination, name)
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            count = 0
            with z.open(info) as source, target.open('xb') as output:
                for chunk in iter(lambda: source.read(1048576), b''):
                    count += len(chunk); written += len(chunk)
                    if count > min(info.file_size, max_file_bytes) or written > max_total_bytes:
                        raise IngestionError('unsafe_archive', 'ZIP streamed size exceeds limits')
                    output.write(chunk)
            if count != info.file_size:
                raise IngestionError('unsafe_archive', 'ZIP advertised and actual bytes differ')
    return destination


def _count_pdf_pages(source, pdfinfo_executable=None, *, record_path=None):
    """Count the actual source PDF, never infer pages from a parser response."""
    if pdfinfo_executable is None:
        try:
            from pypdf import PdfReader
        except ImportError:
            pass
        else:
            try:
                reader = PdfReader(str(source), strict=True)
                if reader.is_encrypted:
                    raise IngestionError('invalid_pdf', 'Encrypted PDF is not supported')
                count = len(reader.pages)
                if count > 0:
                    if record_path:
                        import pypdf
                        _write(record_path, {'method': 'pypdf', 'version': pypdf.__version__,
                            'source_sha256': sha256_file(source), 'page_count': count})
                    return count
            except IngestionError:
                raise
            except Exception as error:
                raise IngestionError('invalid_pdf', 'Source PDF page counting failed') from error
            raise IngestionError('invalid_pdf', 'Source PDF has no pages')
    executable = str(pdfinfo_executable) if pdfinfo_executable else shutil.which('pdfinfo')
    if not executable:
        raise IngestionError('dependency_missing', 'PDF ingestion requires pypdf or configured Poppler pdfinfo')
    command = [executable, str(source)]
    try:
        result = subprocess.run(command, capture_output=True, text=True,
            encoding='utf-8', errors='replace', timeout=30)
    except (OSError, subprocess.TimeoutExpired) as error:
        if record_path:
            _write(record_path, {'method': 'poppler_pdfinfo', 'command': command,
                'source_sha256': sha256_file(source), 'error_type': type(error).__name__, 'error': str(error)})
        raise IngestionError('dependency_missing', 'Configured PDF counter could not run') from error
    if record_path:
        _write(record_path, {'method': 'poppler_pdfinfo', 'command': command, 'returncode': result.returncode,
            'stdout': result.stdout, 'stderr': result.stderr, 'source_sha256': sha256_file(source)})
    match = re.search(r'^Pages:\s+([0-9]+)\s*$', result.stdout, re.M)
    if result.returncode or not match or int(match.group(1)) < 1:
        raise IngestionError('invalid_pdf', 'Source PDF page count is not a verified positive integer')
    if re.search(r'^Encrypted:\s+yes\b', result.stdout, re.M | re.I):
        raise IngestionError('invalid_pdf', 'Encrypted PDF is not supported')
    return int(match.group(1))


def _load_file(path, prefix):
    spec = importlib.util.spec_from_file_location(prefix + '_' + uuid.uuid4().hex, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _provider_class(tools_root):
    return _load_file(Path(tools_root) / 'providers/mineru_http.py', 'ingestion_mineru').MinerUHTTPProvider


def _normalizer(tools_root):
    # Reuse pure functions only; do not invoke the PDF-only adapter/main.
    name = str(Path(tools_root).resolve())
    added = name not in sys.path
    if added: sys.path.insert(0, name)
    try:
        return _load_file(Path(tools_root) / 'normalize_mineru4.py', 'ingestion_normalizer')
    finally:
        if added: sys.path.remove(name)


def _remote_id(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', value):
        raise IngestionError('invalid_parser_response', 'Invalid MinerU resource identifier')
    return value


def _download_outputs(provider, files, folder, *, strict):
    """Keep every available requested raw output, including failed partial work."""
    required = {'markdown': '.md', 'middle_json': '.json', 'structured_content': '.json', 'zip': '.zip'}
    paths = {}
    folder.mkdir()
    for number, entry in enumerate(files, 1):
        outputs = (entry.get('output_files') or {}) if isinstance(entry, dict) else {}
        if not isinstance(outputs, dict):
            if strict: raise IngestionError('invalid_parser_response', 'MinerU output_files is not an object')
            outputs = {}
        if strict and not all(isinstance(outputs.get(fmt), dict) and outputs[fmt].get('file_id') for fmt in required):
            raise IngestionError('missing_artifact', 'MinerU did not return all required output formats')
        for fmt, suffix in required.items():
            info = outputs.get(fmt)
            if not isinstance(info, dict) or not info.get('file_id'): continue
            prefix = '' if len(files) == 1 else f'file_{number:04d}_'
            try:
                value = provider.download_file(_remote_id(info['file_id']))
                if not value: raise IngestionError('missing_artifact', 'MinerU returned an empty output')
                path = folder / (prefix + fmt + suffix)
                with path.open('xb') as stream: stream.write(value)
                paths[fmt] = path
            except Exception as error:
                if strict: raise
                _write(folder / (prefix + fmt + '.download_error.json'),
                    {'error_type': type(error).__name__, 'error': str(error), 'traceback': traceback.format_exc()})
    return paths


def _parse_pdf(source, root, tools_root, mineru_url, tier, *, page_range='all'):
    provider = _provider_class(tools_root)(base_url=mineru_url)
    parsed = root / 'parsed'; parsed.mkdir()
    trace = parsed / 'http'; trace.mkdir()
    request = provider._request
    sequence = 0

    def recorded(method, path, **kwargs):
        nonlocal sequence
        sequence += 1; stem = f'{sequence:05d}'
        details = {'method': method, 'path': path, 'json_body': kwargs.get('json_body')}
        if kwargs.get('binary_body') is not None:
            details['binary_body'] = {'source_sha256': sha256_file(source), 'bytes': len(kwargs['binary_body'])}
        _write(trace / (stem + '.request.json'), details)
        try:
            response = request(method, path, **kwargs)
        except Exception as error:
            _write(trace / (stem + '.error.json'), {'error_type': type(error).__name__,
                'error': str(error), 'traceback': traceback.format_exc()})
            raise
        with (trace / (stem + '.body')).open('xb') as stream: stream.write(response['body'])
        _write(trace / (stem + '.response.json'), {k: v for k, v in response.items() if k != 'body'})
        return response

    provider._request = recorded
    digest = sha256_file(source)
    upload = provider.create_upload(source, digest)
    upload_id = _remote_id(upload.get('id'))
    file_id = provider._extract_file_id(upload)
    if upload.get('status') == 'pending':
        provider.upload_content(upload_id, source)
        state = provider._json('GET', f'/v1/uploads/{upload_id}')
        if state.get('status') != 'completed': state = provider.complete_upload(upload_id, digest)
        if state.get('status') != 'completed':
            raise IngestionError('incomplete_upload', 'MinerU did not confirm a complete source upload')
        file_id = provider._extract_file_id(state)
    elif upload.get('status') == 'completed':
        if not file_id: file_id = provider._extract_file_id(provider._json('GET', f'/v1/uploads/{upload_id}'))
    else:
        raise IngestionError('incomplete_upload', 'Unknown MinerU upload state')
    file_id = _remote_id(file_id)
    job = provider.create_job(file_id, tier=None if tier == 'auto' else tier,
        output_formats=['markdown', 'middle_json', 'structured_content', 'zip'], page_range=page_range)
    job_id = _remote_id(job.get('job_id')); deadline = time.monotonic() + 3600
    while True:
        job = provider.get_job(job_id)
        status = job.get('status')
        if status == 'completed': break
        if status not in ('queued', 'running'):
            if status == 'partial' and isinstance(job.get('files'), list):
                _download_outputs(provider, job['files'], parsed / 'outputs', strict=False)
            raise IngestionError('incomplete_parse', 'MinerU parse is partial, failed, canceled or unknown')
        if time.monotonic() >= deadline: raise IngestionError('parse_timeout', 'MinerU parsing exceeded the task budget')
        time.sleep(min(provider.poll_interval, max(0, deadline - time.monotonic())))
    files = job.get('files')
    if (not isinstance(files, list) or len(files) != 1 or not isinstance(files[0], dict)
            or files[0].get('status') != 'completed'):
        if isinstance(files, list): _download_outputs(provider, files, parsed / 'outputs', strict=False)
        raise IngestionError('incomplete_parse', 'Expected exactly one completed parsed file')
    progress = job.get('progress') or {}
    if progress.get('failed', 0) != 0:
        _download_outputs(provider, files, parsed / 'outputs', strict=False)
        raise IngestionError('incomplete_parse', 'MinerU reported failed parse units')
    # Ignore server-controlled display names for filesystem writes.
    paths = _download_outputs(provider, files, parsed / 'outputs', strict=True)
    safe_extract_zip(paths['zip'], parsed / 'unpacked')
    _write(parsed / 'parser_manifest.json', {'provider': provider.provider_id, 'requested_tier': tier,
        'source_sha256': digest, 'job_id': job_id, 'job': job,
        'outputs': {k: _fingerprint(v, root) for k, v in paths.items()}})
    return paths


def _pages(value, expected, label):
    pages = value.get('pages') if isinstance(value, dict) else None
    if not isinstance(pages, list) or len(pages) != expected:
        raise IngestionError('page_coverage_failed', label + ' does not cover the real source page count')
    for pos, page in enumerate(pages):
        if not isinstance(page, (dict, list)):
            raise IngestionError('page_coverage_failed', label + ' contains an invalid page')
        if isinstance(page, dict):
            for key in ('page_idx', 'page_index'):
                if key in page and (type(page[key]) is not int or page[key] != pos):
                    raise IngestionError('page_coverage_failed', label + ' page order/identity is invalid')
            if 'pdf_page' in page and page['pdf_page'] != pos + 1:
                raise IngestionError('page_coverage_failed', label + ' PDF locator is invalid')
    return pages


def _explicit_images(node):
    if isinstance(node, dict):
        for key, value in node.items():
            if key in ('image_path', 'img_path') and isinstance(value, str): yield value
            else: yield from _explicit_images(value)
    elif isinstance(node, list):
        for value in node: yield from _explicit_images(value)


def _checked_png_dimensions(path, maximum=2400):
    """Verify bounded PNG dimensions, chunk framing and checksums."""
    if not path.is_file() or path.is_symlink() or not 0 < path.stat().st_size <= 64 * 1024 * 1024:
        raise IngestionError('page_render_failed', 'Rendered page is absent or outside image byte limits')
    data = path.read_bytes()
    if len(data) < 45 or data[:8] != b'\x89PNG\r\n\x1a\n' or data[8:16] != b'\x00\x00\x00\rIHDR':
        raise IngestionError('page_render_failed', 'Renderer did not produce a framed PNG')
    width, height = struct.unpack('>II', data[16:24])
    if not (1 <= width <= maximum and 1 <= height <= maximum and width * height <= maximum * maximum):
        raise IngestionError('page_render_failed', 'Rendered page exceeds image dimension limits')
    pos, has_data, has_end = 8, False, False
    while pos < len(data):
        if pos + 12 > len(data): raise IngestionError('page_render_failed', 'Truncated PNG chunk')
        length = struct.unpack('>I', data[pos:pos + 4])[0]
        end = pos + 12 + length
        if end > len(data): raise IngestionError('page_render_failed', 'Truncated PNG payload')
        kind = data[pos + 4:pos + 8]
        crc = struct.unpack('>I', data[end - 4:end])[0]
        if zlib.crc32(data[pos + 4:end - 4]) & 0xffffffff != crc:
            raise IngestionError('page_render_failed', 'Rendered PNG checksum mismatch')
        if kind == b'IDAT' and length: has_data = True
        if kind == b'IEND':
            has_end = length == 0 and end == len(data)
            break
        pos = end
    if not has_data or not has_end:
        raise IngestionError('page_render_failed', 'Rendered PNG is incomplete')
    return width, height


def _render_source_page(source, asset_root, pdf_page, source_sha256, record_path, *, pdftoppm_executable=None):
    """Recover a real whole PDF page, never claim an OCR crop or interpretation."""
    if type(pdf_page) is not int or not 1 <= pdf_page <= 10000:
        raise IngestionError('page_render_failed', 'Invalid source PDF page')
    if sha256_file(source) != source_sha256:
        raise IngestionError('source_changed', 'Source PDF changed before page recovery')
    relative = f'images/source_pdf_page_{pdf_page:04d}.png'
    image = _inside(asset_root, relative)
    if image.exists() or image.is_symlink():
        raise IngestionError('artifact_conflict', 'Source-page recovery cannot overwrite a parser asset')
    executable = str(pdftoppm_executable) if pdftoppm_executable else shutil.which('pdftoppm')
    if not executable:
        raise IngestionError('dependency_missing', 'Explicit source-page recovery requires configured Poppler pdftoppm')
    image.parent.mkdir(parents=True, exist_ok=True)
    scale_to = 2400
    command = [executable, '-f', str(pdf_page), '-l', str(pdf_page), '-scale-to', str(scale_to),
        '-singlefile', '-png', str(source), str(image.with_suffix(''))]
    transcript = {'schema_version': 'localmm-rag.source-page-render.v1',
        'origin': 'source_pdf_page_recovery', 'reason': 'parser_missing_visual_asset', 'whole_page': True,
        'source_pdf_sha256': source_sha256, 'pdf_page': pdf_page, 'scale_to': scale_to,
        'renderer': 'poppler_pdftoppm', 'command': command, 'image_path': relative}
    try:
        result = subprocess.run(command, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=90)
    except (OSError, subprocess.TimeoutExpired) as error:
        _write(record_path, {**transcript, 'error_type': type(error).__name__, 'error': str(error)})
        raise IngestionError('page_render_failed', 'Source PDF page renderer did not complete') from error
    try:
        after = sha256_file(source)
    except OSError:
        after = None
    transcript.update(returncode=result.returncode, stdout=result.stdout, stderr=result.stderr,
        source_pdf_sha256_after=after, source_unchanged=after == source_sha256)
    # Save even nonzero/invalid output transcripts before rejecting the attempt.
    _write(record_path, transcript)
    if after != source_sha256:
        raise IngestionError('source_changed', 'Source PDF changed during page recovery')
    if result.returncode:
        raise IngestionError('page_render_failed', 'Source PDF page renderer reported failure')
    width, height = _checked_png_dimensions(image, maximum=scale_to)
    return {**transcript, 'sha256': sha256_file(image), 'bytes': image.stat().st_size,
        'pixel_width': width, 'pixel_height': height}


def _normalize_pdf(root, paths, tools_root, book_id, title, count, source, *, source_sha256=None,
                   allow_source_page_recovery=False, pdftoppm_executable=None,native_source=None):
    middle = json.loads(paths['middle_json'].read_text('utf-8-sig'))
    structured = json.loads(paths['structured_content'].read_text('utf-8-sig'))
    _pages(middle, count, 'middle_json'); pages = _pages(structured, count, 'structured_content')
    # Native CSV facts come from the cell-verified primary model, not a
    # separately rendered Markdown/structured export that may disagree.
    if native_source is not None:pages=_pages(middle,count,'native_middle_json')
    candidates = list((root / 'parsed/unpacked').rglob('model_output.json'))
    if len(candidates) != 1:
        raise IngestionError('missing_artifact', 'Expected one preserved model_output.json in MinerU ZIP')
    asset_root = candidates[0].parent
    _pages(json.loads(candidates[0].read_text('utf-8-sig')), count, 'model_output')
    helpers = _normalizer(tools_root)
    allowed_types = BODY_TYPES | VISUAL_TYPES | HEADING_TYPES | DECORATION_TYPES
    normalized, total, images, recovered = [], 0, set(), {}
    counter_path = root / 'ingestion/pdf_count.json'
    def recovered_page(page):
        if page not in recovered:
            counter = json.loads(counter_path.read_text('utf-8-sig'))
            if (not isinstance(source_sha256, str) or counter.get('source_sha256') != source_sha256
                    or type(counter.get('page_count')) is not int or counter['page_count'] != count
                    or not 1 <= page <= count or sha256_file(source) != source_sha256):
                raise IngestionError('source_changed', 'Source-page recovery requires the bound original PDF and counter')
            proof = _render_source_page(source, asset_root, page, source_sha256,
                root / f'ingestion/source_page_recovery/page_{page:04d}.json',
                pdftoppm_executable=pdftoppm_executable)
            recovered[page] = {**proof, 'source_counter': _fingerprint(counter_path, root), 'blocks': []}
        return recovered[page]
    for page_idx, page in enumerate(pages):
        raw = page if isinstance(page, list) else page.get('blocks', page.get('content'))
        if not isinstance(raw, list) or not raw or any(not isinstance(b, dict) for b in raw):
            raise IngestionError('page_coverage_failed', 'Empty/invalid parsed page needs explicit source review')
        blocks = []
        for ordinal, block in enumerate(helpers.extract_page_blocks(page)):
            block_id = f'full_p{page_idx:04d}_b{ordinal:04d}'
            kind = block.get('type', 'unknown')
            if kind not in allowed_types:
                raise IngestionError('unknown_content_type', 'Unreviewed parsed block type: ' + str(kind))
            # Check original explicit paths before the legacy normalizer strips ./.
            for image in _explicit_images(block):
                path = _inside(asset_root, image)
                if not path.is_file() or path.stat().st_size == 0:
                    raise IngestionError('missing_image', 'Parser referenced a missing or empty asset')
            collected = helpers.collect_structure(block.get('content', block.get('text')))
            refs = list(dict.fromkeys(list(_explicit_images(block)) + collected['image_paths']))
            for image in refs:
                path = _inside(asset_root, image)
                if not path.is_file() or path.stat().st_size == 0:
                    raise IngestionError('missing_image', 'Parser referenced a missing or empty asset')
                images.add(image)
            text = '\n'.join(collected['texts']).strip()
            html = '\n'.join(collected['html_tables']) or None
            if native_source is not None:
                text=native_source.read_bytes().decode('utf-8-sig')
                html=middle['pages'][0]['blocks'][0]['content'][0]['content']
            provenance = []
            if kind in VISUAL_TYPES and not refs:
                if not allow_source_page_recovery:
                    raise IngestionError('missing_image', 'Visual block has no preserved image asset')
                recovery = recovered_page(page_idx + 1)
                refs = [recovery['image_path']]
                images.update(refs)
                recovery['blocks'].append({'block_id': block_id,
                    'original_block_id': block.get('block_id') or block.get('id') or block_id,
                    'source_index': block.get('index', ordinal), 'bbox': helpers.safe_bbox(block.get('bbox')),
                    'reason': 'parser_missing_visual_asset'})
                provenance = [{'origin': 'source_pdf_page_recovery', 'whole_page': True,
                    'reason': 'parser_missing_visual_asset', 'source_pdf_sha256': source_sha256,
                    'pdf_page': page_idx + 1, 'image_path': recovery['image_path'], 'sha256': recovery['sha256'],
                    'block_id': block_id, 'bbox': helpers.safe_bbox(block.get('bbox'))}]
            if not (text or html or refs) and kind in BODY_TYPES | VISUAL_TYPES:
                raise IngestionError('empty_content', 'Parsed content block has no preserved payload')
            blocks.append({'block_id': block_id, 'page_idx': page_idx,
                'pdf_page': page_idx + 1, 'ordinal': ordinal, 'source_index': block.get('index', ordinal),
                'type': kind, 'sub_type': block.get('sub_type'), 'level': block.get('level'),
                'bbox': helpers.safe_bbox(block.get('bbox')), 'text': text, 'html': html,
                'captions': collected['captions'], 'image_paths': refs,
                **({'image_provenance': provenance} if provenance else {})})
        total += len(blocks)
        normalized.append({'page_idx': page_idx, 'pdf_page': page_idx + 1, 'printed_page': None,
            'block_count': len(blocks), 'blocks': blocks})
    document = {'schema_version': 'localmm-rag.normalized-document.v1',
        'created_at': datetime.now(timezone.utc).isoformat(), 'book': {'book_id': book_id, 'title': title},
        'segment': {'segment_id': 'full', 'parser_name': 'mineru_http_v1', 'page_count': count},
        'source': {'pdf': source.relative_to(root).as_posix(), 'markdown': paths['markdown'].relative_to(root).as_posix(),
            'middle_json': paths['middle_json'].relative_to(root).as_posix(),
            'structured_content': paths['structured_content'].relative_to(root).as_posix(),
            'model_output': candidates[0].relative_to(root).as_posix(),
            **({'native':native_source.relative_to(root).as_posix(),'source_kind':'csv','locator_kind':'rendered_pdf_page',
                'normalization_input':'native_middle_and_original_csv'} if native_source is not None else {})},
        'statistics': {'page_count': count, 'block_count': total, 'referenced_image_count': len(images)},
        'pages': normalized}
    _write(root / 'normalized/document.json', document)
    if recovered:
        _write(root / 'parsed/source_page_recovery.json', {'schema_version': 'localmm-rag.source-page-recovery.v1',
            'allow_source_page_recovery': True, 'source_pdf_sha256': source_sha256,
            'interpretation_performed': False, 'pages': [recovered[p] for p in sorted(recovered)]})
    # Include unreferenced assets too, while distinguishing referenced assets.
    image_files = [p for p in asset_root.rglob('*') if p.is_file() and p.suffix.lower() in ('.jpg', '.jpeg', '.png', '.webp', '.bmp', '.gif', '.svg')]
    recovery_by_path = {proof['image_path']: proof for proof in recovered.values()}
    assets = []
    for path in sorted(image_files):
        relative = path.relative_to(asset_root).as_posix()
        proof = recovery_by_path.get(relative)
        row = {**_fingerprint(path, asset_root), 'referenced': relative in images,
            'origin': 'source_pdf_page_recovery' if proof else 'mineru_output'}
        if proof: row['source_page_recovery'] = proof
        assets.append(row)
    _write(root / 'parsed/assets_manifest.json', {'schema_version': 'localmm-rag.assets.v1',
        'assets_root': asset_root.relative_to(root).as_posix(), 'assets': assets})
    return document, asset_root


def _embedding_json(url, payload=None):
    from .indexing import api_json
    return api_json(url, payload)


def _build_indexes(root, corpus, api, model, expected_digest):
    # Isolate the reused builder namespace so archiving cannot patch chat globals.
    # Keep the namespace isolated while retaining relative package imports
    # (including the same request-scoped cancellation ContextVar).
    module = _load_file(Path(__file__).with_name('indexing.py'), __package__ + '.ingestion_indexing')
    folder = root / 'ingestion/embedding'; folder.mkdir(parents=True)
    sequence = 0
    def request(url, payload=None, deadline=None):
        nonlocal sequence
        sequence += 1; stem = f'{sequence:05d}'
        _write(folder / (stem + '.request.json'), {'url': url, 'payload': payload})
        try:
            value = _embedding_json(url, payload)
        except Exception as error:
            if isinstance(error, HTTPError):
                with (folder / (stem + '.error.body')).open('xb') as stream: stream.write(error.read())
            _write(folder / (stem + '.error.json'), {'error_type': type(error).__name__,
                'error': str(error), 'traceback': traceback.format_exc()})
            raise
        _write(folder / (stem + '.response.json'), value)
        if url.endswith('/api/tags'):
            matching = [m for m in value.get('models', []) if m.get('name') == model or m.get('model') == model]
            if len(matching) != 1 or matching[0].get('digest') != expected_digest:
                raise IngestionError('embedding_identity_mismatch', 'Embedding model differs from configured baseline')
        else:
            if payload.get('model') != model or payload.get('truncate') is not False:
                raise IngestionError('embedding_contract_failed', 'Embedding must use the configured nontruncated baseline')
            request(api.rstrip('/') + '/api/tags')
        return value
    module.api_json = request
    request(api.rstrip('/') + '/api/tags')
    module.build_bm25(corpus, corpus.parent / 'indices/bm25')
    module.build_dense(corpus, corpus.parent / 'indices/dense_bge_m3_ctx8192_batch8192',
        api=api, model=model, num_ctx=8192, num_batch=8192)
    request(api.rstrip('/') + '/api/tags')


def _fingerprint(path, root):
    path, root = Path(path).resolve(), Path(root).resolve()
    if not path.is_file() or not path.is_relative_to(root):
        raise IngestionError('missing_artifact', 'Artifact is missing or outside its attempt')
    return {'path': path.relative_to(root).as_posix(), 'sha256': sha256_file(path), 'bytes': path.stat().st_size}


def ingest_source(source: Path, book_root: Path, book_id: str, title: str, *, tools_root: Path,
                  mineru_url='http://127.0.0.1:8000', embedding_api='http://127.0.0.1:11435',
                  tier='auto', on_stage=None, version='v1', expected_embedding_digest=None,
                  embedding_model='bge-m3:567m-fp16', pdfinfo_executable: Path | None = None,
                  allow_source_page_recovery=False, pdftoppm_executable: Path | None = None,native_pdf_renderer=None,
                  native_document_converter=None):
    """Return a candidate ready manifest; the store must independently reverify.

    Source may already be the worker's hash-checked copy. Only a new root, empty
    root, or root containing that one source is accepted; retries get new roots.
    """
    source, root = Path(source).resolve(), Path(book_root).resolve()
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', book_id or '') or book_id.endswith('.'):
        raise IngestionError('invalid_book_id', 'Invalid book identity')
    if not isinstance(title, str) or not title.strip() or not isinstance(version, str) or not version:
        raise IngestionError('invalid_metadata', 'A title and version are required')
    if not source.is_file() or source.stat().st_size == 0:
        raise IngestionError('invalid_source', 'Source is missing or empty')
    kind=source.suffix.lower().lstrip('.')
    native=kind=='csv' and callable(native_pdf_renderer)
    native_document=kind in ('docx','md') and callable(native_document_converter)
    if kind!='pdf' and not native and not native_document:
        raise IngestionError('not_supported', 'This pipeline supports PDF; native-format locators are not yet integrated')
    if native_document:
        from .native_document import preflight_native
        try:preflight_native(source.read_bytes(),kind)
        except ValueError as error:raise IngestionError('native_document_invalid',str(error)) from error
    if native:
        from .native_csv import csv_rows,MAX_CSV_BYTES
        try:
            if source.stat().st_size>MAX_CSV_BYTES:raise ValueError('CSV source exceeds the 2 MiB adapter limit')
            csv_rows(source.read_bytes())
        except ValueError as error:raise IngestionError('native_csv_invalid',str(error)) from error
    if tier not in ('auto', 'flash', 'basic', 'standard', 'advanced'):
        raise IngestionError('invalid_tier', 'Unsupported MinerU tier')
    if type(allow_source_page_recovery) is not bool:
        raise IngestionError('invalid_recovery_policy', 'Source-page recovery must be explicitly configured as a boolean')
    if not isinstance(expected_embedding_digest, str) or not re.fullmatch(r'[a-f0-9]{64}', expected_embedding_digest):
        raise IngestionError('embedding_identity_missing', 'Configured baseline embedding digest is required')
    if root.exists() and any(p.name != 'source' for p in root.iterdir()):
        raise FileExistsError('Attempt already contains outputs; use a new attempt')
    root.mkdir(parents=True, exist_ok=True)
    stage = 'parsing'
    try:
        source_folder = _inside(root, 'source'); source_folder.mkdir(exist_ok=True)
        staged = source_folder / ('source.'+kind)
        digest = sha256_file(source)
        existing = list(source_folder.iterdir())
        if existing and (len(existing) != 1 or existing[0].resolve() != source or source.parent != source_folder):
            raise FileExistsError('Attempt source directory already contains another original')
        if source.parent == source_folder:
            staged = source
        else:
            with source.open('rb') as input_stream, staged.open('xb') as output:
                shutil.copyfileobj(input_stream, output)
        if sha256_file(staged) != digest or sha256_file(source) != digest:
            raise IngestionError('source_changed', 'Source changed while it was copied')
        _write(root / 'ingestion/source_manifest.json', {'source_sha256': digest, 'source_bytes': staged.stat().st_size,
            'source_kind':kind,'locator_kind':'rendered_pdf_candidates' if native_document else 'rendered_pdf_page' if native else 'pdf_page','simulated':False})
        _write(root / 'ingestion/source_page_recovery_policy.json', {'allow_source_page_recovery': allow_source_page_recovery,
            'pdftoppm_executable': str(pdftoppm_executable) if pdftoppm_executable else None,
            'scale_to': 2400, 'whole_page': True, 'interpretation_performed': False})
        def notify(value, details):
            nonlocal stage
            stage = value
            _write(root / 'ingestion' / (value + '.json'), {'stage': value, 'at': datetime.now(timezone.utc).isoformat(), **details})
            if on_stage: on_stage(value, details)
        notify('parsing', {'source_sha256': digest})
        pdf_source=staged;pdf_digest=digest;native_check=None
        if native_document:
            try:document_result=native_document_converter(staged,root/'ingestion/native_document')
            except ValueError as error:raise IngestionError('native_document_invalid',str(error)) from error
            pdf_source=Path(document_result['pdf_path']).resolve()
            if not pdf_source.is_relative_to(root) or not pdf_source.is_file():
                raise IngestionError('native_document_invalid','Native PDF escaped the attempt')
            pdf_digest=sha256_file(pdf_source)
        if native:
            from .native_csv import validate_csv_cells
            paths=_parse_pdf(staged,root,tools_root,mineru_url,'flash',page_range=None)
            native_middle=json.loads(paths['middle_json'].read_text(encoding='utf-8-sig'))
            try:
                native_check=validate_csv_cells(staged.read_bytes(),native_middle)
                pdf_bytes=native_pdf_renderer(native_middle,root/'ingestion/native_render')
            except ValueError as error:raise IngestionError('native_csv_invalid',str(error)) from error
            if not isinstance(pdf_bytes,bytes) or not pdf_bytes.startswith(b'%PDF-'):raise IngestionError('native_csv_invalid','Native renderer must produce PDF bytes')
            pdf_source=source_folder/'view.pdf'
            with pdf_source.open('xb') as stream:stream.write(pdf_bytes)
            pdf_digest=sha256_file(pdf_source)
        count = _count_pdf_pages(pdf_source, pdfinfo_executable, record_path=root / 'ingestion/pdf_counter.json')
        _write(root / 'ingestion/pdf_count.json', {'page_count': count, 'source_sha256':pdf_digest,
            'method': 'pypdf_or_poppler_pdfinfo', 'explicit_executable': str(pdfinfo_executable) if pdfinfo_executable else None})
        if native and count!=1:raise IngestionError('native_csv_invalid','CSV view must fit one actual PDF page; multi-page tables are not truncated')
        if not native and not native_document:paths = _parse_pdf(staged, root, tools_root, mineru_url, tier)
        notify('normalizing', {'page_count': count})
        if native_document:
            from .native_document_ingestion import prepare_native
            try:document,assets,native_files=prepare_native(root,staged,document_result,count,book_id,title,
                analysis_container=getattr(native_document_converter,'analysis_container','localmm-mineru-api'))
            except ValueError as error:raise IngestionError('native_document_invalid',str(error)) from error
        else:
            document, assets = _normalize_pdf(root, paths, tools_root, book_id, title, count,pdf_source,
                source_sha256=pdf_digest, allow_source_page_recovery=allow_source_page_recovery or native,
                pdftoppm_executable=pdftoppm_executable,native_source=staged if native else None)
        if native:
            # Logical native page 1 is mapped only after the complete table is
            # verified to render onto exactly one actual PDF page.
            _write(root/'ingestion/conversion.json',{'schema_version':'localmm-rag.native-pdf-view.v1',
                'source_kind':'csv','source_sha256':digest,'source_pdf_sha256':pdf_digest,
                'native_middle_sha256':sha256_file(paths['middle_json']),'rendered_pdf_pages':count,
                'native_logical_pages':1,**native_check})
        corpus_dir = root / 'corpus/versions/full_v2'
        build_corpus(root, corpus_dir)
        corpus = corpus_dir / 'chunks.jsonl'
        rows = [json.loads(line) for line in corpus.read_text('utf-8').splitlines() if line.strip()]
        if not rows or not audit_coverage(document, rows)['passed']:
            raise IngestionError('coverage_failed', 'Corpus does not preserve all normalized content')
        notify('indexing', {'chunk_count': len(rows), 'expected_embedding_digest': expected_embedding_digest})
        _build_indexes(root, corpus, embedding_api, embedding_model, expected_embedding_digest)
        if sha256_file(staged) != digest:
            raise IngestionError('source_changed', 'Source changed during ingestion')
        files = {'source': staged, 'normalized': root / 'normalized/document.json', 'corpus': corpus,
            'corpus_manifest': corpus_dir / 'manifest.json', 'coverage': corpus_dir / 'coverage.json',
            'bm25_index': corpus_dir / 'indices/bm25/bm25_index.jsonl', 'bm25_manifest': corpus_dir / 'indices/bm25/manifest.json',
            'dense_index': corpus_dir / 'indices/dense_bge_m3_ctx8192_batch8192/dense_index.npz',
            'dense_manifest': corpus_dir / 'indices/dense_bge_m3_ctx8192_batch8192/manifest.json',
            'assets_manifest': root / 'parsed/assets_manifest.json'}
        if native:
            files.update(rendered_pdf=pdf_source,conversion_proof=root/'ingestion/conversion.json',
                native_middle=paths['middle_json'],rendered_pdf_counter=root/'ingestion/pdf_count.json')
        if native_document:files.update(native_files)
        if (root / 'parsed/source_page_recovery.json').is_file():
            files['source_page_recovery'] = root / 'parsed/source_page_recovery.json'
        manifest = {'schema_version': 'localmm-rag.book-ready.v1', 'book_id': book_id, 'version': version,
            'title':title,'source_sha256':digest,'source_kind':kind,'locator_kind':'rendered_pdf_candidates' if native_document else 'rendered_pdf_page' if native else 'pdf_page',
            'simulated': False, 'page_count': count, 'assets_root': assets.relative_to(root).as_posix(),
            'artifacts': {key: _fingerprint(path, root) for key, path in files.items()},
            'expected_embedding_digest': expected_embedding_digest,
            'checks': {'parser_completed': True, 'source_pages_verified': True, 'page_coverage_passed': True,
                'assets_verified': True, 'coverage_passed': True, 'indexes_complete': True}}
        if native or native_document:manifest['source_pdf_sha256']=pdf_digest
        if native_document:
            manifest['checks'].update(source_pages_verified=False,rendered_view_pages_counted=True,
                native_structure_retained=True,native_page_binding_verified=False,candidate_locator=True)
        _write(root / 'ready_manifest.json', manifest)
        return manifest
    except Exception as error:
        failure = root / 'ingestion/failure.json'
        if not failure.exists():
            _write(failure, {'stage': stage, 'code': getattr(error, 'code', 'ingestion_failed'),
                'error_type': type(error).__name__, 'error': str(error), 'traceback': traceback.format_exc()})
        if isinstance(error, (IngestionError, FileExistsError)): raise
        raise IngestionError('ingestion_failed', 'Ingestion failed; original checkpoint retained') from error
