"""Hash-bound original headings for navigation, independent of retrieval chunks.

Consecutive headings need not have a following body chunk. Keep their actual
source page rather than changing the original corpus or interpreting a number
inside the heading as a page locator. No model or external service is used.
"""
import hashlib
import json
from pathlib import Path

from .corpus_v2 import HEADING_TYPES, _source_record
from .evidence import checked_asset_bytes


def load_source_document(root, declaration, expected_book_id):
    """Read only a manifest-declared normalized file with matching bytes/book."""
    root = Path(root).resolve()
    relative = declaration.get('path')
    if not isinstance(relative, str) or not relative or Path(relative).is_absolute():
        raise ValueError('Invalid normalized source path')
    path = (root/relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError('Normalized source escapes registered book')
    raw = checked_asset_bytes(path, declaration.get('sha256'))
    document = json.loads(raw.decode('utf-8-sig'))
    if (not isinstance(document, dict)
            or document.get('schema_version') != 'localmm-rag.normalized-document.v1'
            or document.get('book', {}).get('book_id') != expected_book_id):
        raise ValueError('Normalized document identity differs')
    return document


def heading_navigation_rows(document, book_id=None):
    """Return literal heading rows and an audit; duplicate text stays per page."""
    original_book = document.get('book', {}).get('book_id')
    book = original_book if book_id is None else book_id
    if not isinstance(original_book, str) or not original_book or not isinstance(book, str) or not book:
        raise ValueError('Missing heading source book identity')
    seen_blocks, seen_pages, rows, empty, records = set(), set(), [], [], []
    for page in document.get('pages', []):
        number = page.get('pdf_page')
        if type(number) is not int or number < 1 or number in seen_pages:
            raise ValueError('Invalid or duplicate normalized page')
        seen_pages.add(number)
        for block in page.get('blocks', []):
            ident = block.get('block_id')
            if not isinstance(ident, str) or not ident or ident in seen_blocks:
                raise ValueError('Missing or duplicate normalized block identity')
            seen_blocks.add(ident)
            if type(block.get('pdf_page')) is not int or block['pdf_page'] != number:
                raise ValueError('Normalized block differs from source page')
            if block.get('type') not in HEADING_TYPES:
                continue
            text = block.get('text') or ''
            if not isinstance(text, str):
                raise ValueError('Invalid heading source text')
            if not text.strip():
                empty.append(ident)
                continue
            cid = f'__source_heading__:{book}::{ident}'
            # A source heading is a locator, not a claim that the chapter text
            # or its figures were retrieved, read, or judged sufficient.
            rows.append({'chunk_id':cid, 'book_id':book, 'text':text, 'semantic_text':text,
                'content_type':'source_heading_navigation', 'navigation_only':True,
                'pdf_page_start':number, 'pdf_page_end':number, 'printed_page':None,
                'source_blocks':[_source_record(block)], 'heading_path':[text],
                'captions':[], 'image_paths':[], 'block_ids':[ident]})
            records.append({'block_id':ident, 'pdf_page':number, 'navigation_id':cid,
                'text_sha256':hashlib.sha256(text.encode('utf-8')).hexdigest()})
    return rows, {'source_book_id':original_book, 'navigation_book_id':book,
        'nonempty_headings':len(rows), 'empty_heading_ids':empty,
        'records':records, 'printed_page_mapping_inferred':False,
        'scope':'original heading locator coverage only; no relevance or OCR correctness claim'}
