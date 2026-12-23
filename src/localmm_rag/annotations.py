"""Small source-checked annotation overlay; original OCR remains immutable."""
import re


def validate_annotations(raw,corpus_sha256,pdf_sha256,chunks,checked_images=None):
    if raw.get('corpus_sha256')!=corpus_sha256 or raw.get('source_pdf_sha256')!=pdf_sha256:
        raise ValueError('Source-checked annotations refer to a different book/version')
    result={}
    for row in raw.get('records',[]):
        cid=row.get('chunk_id')
        if cid not in chunks or cid in result or set(row.get('source_block_ids',[]))!=set(chunks[cid]['block_ids']):
            raise ValueError('Source-checked annotation block lineage differs')
        page=row.get('pdf_page');chunk=chunks[cid]
        if type(page) is not int or not chunk['pdf_page_start']<=page<=chunk['pdf_page_end']:
            raise ValueError('Source-checked annotation page differs from its source chunk')
        image_sha=row.get('source_image_sha256','')
        if not isinstance(image_sha,str) or not re.fullmatch(r'[0-9a-f]{64}',image_sha):
            raise ValueError('Source-checked annotation requires an image SHA256')
        # The caller hashes actual book assets / rendered pages, not this record.
        if checked_images is None or image_sha not in checked_images.get((cid,page),set()):
            raise ValueError('Annotation image was not verified for this chunk and page')
        if not row.get('checked_facts') or not all(isinstance(x,str) and x.strip() for x in row['checked_facts']):
            raise ValueError('Empty source-checked facts')
        result[cid]=row
    return result
