"""Source metadata and allowlisted local assets; no arbitrary filesystem access."""
from pathlib import Path
import re
import hashlib
from copy import deepcopy
from .indexing import sha256_file


def allowed_asset_paths(chunks, parsed_root):
    """Keep every source path, including identical figures in different chunks."""
    root=Path(parsed_root).resolve()
    result={}
    for chunk in chunks:
        for relative in chunk.get('image_paths',[]):
            path=(root/relative).resolve()
            if root not in path.parents or not path.is_file() or path.suffix.lower() not in ('.jpg','.jpeg','.png','.webp'):
                continue
            result[path]=sha256_file(path)
    return result


def allowed_assets(chunks, parsed_root):
    # HTTP lookup needs one path per digest; provenance needs the full mapping.
    return {sha:path for path,sha in allowed_asset_paths(chunks,parsed_root).items()}


def evidence_bundle(chunks):
    chunks=list(chunks)
    result = [{'id':f'E{n}','chunk_id':c['chunk_id'],'pdf_pages':[c['pdf_page_start'],c['pdf_page_end']],
             'text':c['semantic_text'],'content_type':c.get('content_type','text'),'image_paths':c.get('image_paths',[])}
            for n,c in enumerate(chunks,1)]
    for evidence, chunk in zip(result, chunks):
        if 'book_ref' in chunk:
            evidence.update({key: chunk[key] for key in
                ('book_id','version','book_ref','source_sha256','book_title','original_chunk_id')})
            evidence.update({key:chunk[key] for key in ('source_kind','locator_kind','source_pdf_sha256','source_scope','temporary_document_id') if key in chunk})
            if chunk.get('locator_kind')=='rendered_pdf_candidates':
                evidence.update({key:deepcopy(chunk[key]) for key in ('candidate_pdf_pages','locator_status','native_ast_pointers') if key in chunk})
                evidence['locator_warning']='生成PDF候选页，待核验；原生文字/公式/表格来自原件解析，页码不是精确绑定，不能声称已看过原页。'
    return result


def checked_asset_bytes(path, expected_sha256):
    """The bytes checked are the very same bytes sent; reject mutation/deletion."""
    content=Path(path).read_bytes()
    if hashlib.sha256(content).hexdigest()!=expected_sha256:
        raise ValueError('Allowlisted asset changed after registration')
    return content


def normalize_attachment_links(raw, attachment_paths):
    """Drop links only to files actually attached by our trusted runner.

    The caller still validates citations and the upstream review afterwards.
    Public source/image URLs are always built from registered assets elsewhere.
    Unknown URLs and markup remain untouched so the strict guard rejects them.
    """
    result=deepcopy(raw);audit={'removed_attachment_links':0}
    if not isinstance(result,dict) or not isinstance(result.get('answer'),str):return result,audit
    allowed=set(attachment_paths)
    allowed.update(path.rsplit('/',1)[-1] for path in attachment_paths)
    def replace(match):
        if match.group(3) not in allowed:return match.group(0)
        audit['removed_attachment_links']+=1
        return match.group(2)
    result['answer']=re.sub(r'(!?)\[([^\]\n]*)\]\(([^()\s]+)\)',replace,result['answer'])
    return result,audit


def validate_answer(raw, allowed_ids, *, require_citations=True):
    if not isinstance(raw,dict) or raw.get('status') not in ('answered','partial','insufficient','clarify'):
        raise ValueError('Invalid answer status')
    if not isinstance(raw.get('answer'),str) or not raw['answer'].strip():
        raise ValueError('Empty answer')
    if re.search(r'[\x00-\x09\x0b-\x1f]',raw['answer']):
        raise ValueError('Answer contains a control character, possibly a broken formula escape')
    groups=[]
    for bracket in re.findall(r'\[([^\]\n]*)\]',raw['answer']):
        if re.search(r'E\d+',bracket):
            if not re.fullmatch(r'\s*E\d+(?:\s*[,，、]\s*E\d+)*\s*',bracket):
                raise ValueError('Unsupported evidence citation group')
            groups.append(bracket)
    inline={cid for group in groups for cid in re.findall(r'E\d+',group)}
    ids=raw.get('evidence_ids',sorted(inline,key=lambda x:int(x[1:])))
    if not isinstance(ids,list) or not all(isinstance(x,str) for x in ids) or not set(ids)<=set(allowed_ids):
        raise ValueError('Answer contains unknown evidence citations')
    if require_citations and raw['status'] in ('answered','partial') and not ids:
        raise ValueError('A factual answer requires citations')
    if inline!=set(ids) or not inline<=set(allowed_ids):
        raise ValueError('Inline citations differ from declared evidence IDs')
    if re.search(r'!\[|<\s*(?:img|iframe|script|a)\b|\]\s*\(|https?://',raw['answer'],re.I):
        raise ValueError('Model emitted unapproved links or image markup')
    return {'status':raw['status'],'answer':raw['answer'].strip(),'evidence_ids':list(dict.fromkeys(ids))}
