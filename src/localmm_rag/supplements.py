"""Source-bound presentation only: no inference, new retrieval, or page rendering.

Showing an extracted figure/formula does not certify it or imply a model saw it.
Keep the answer's citation set and full retrieval evidence unchanged.
"""
from pathlib import Path
import hashlib
import re
from .evidence import checked_asset_bytes

_MATH=re.compile(r'\$\$(.*?)\$\$|\\\[(.*?)\\\]',re.S)
# Dify converts \(...\) to math, but single-dollar rendering is off by default.
_BODY_MATH=re.compile(_MATH.pattern+r'|(?<!\\)\\\(([^\r\n]*?)\\\)',re.S)
_CODE_SPAN=re.compile(r'(?<!`)(`+)(?!`)[\s\S]*?(?<!`)\1(?!`)')
_ANSWER_MARKUP=re.compile(_CODE_SPAN.pattern+'|'+_BODY_MATH.pattern
    +r'|(?<![\\$])\$(?P<inline>[^$\r\n]{1,2000}?)(?<!\\)\$(?![$\d])',re.S)
_UNSAFE=re.compile(r'\\(?:href|url|includegraphics|html\w*|class|style|def|gdef|edef|xdef|let|newcommand|renewcommand|require)\b',re.I)
_FORMULA_LOCATION_RANK={'unlocated':0,'candidate_only':1,'source_block_page':2}

# In plain prose, recognize an explicitly introduced equality of scalar terms.
# A bare expression must end at prose punctuation, a citation or a unit label.
_SCALAR=r'(?:Δ?[A-Za-z](?:_[A-Za-z0-9]{1,24})?|[0-9]{1,9}(?:\.[0-9]{1,9})?)'
_SIMPLE_EQUALITY=rf'{_SCALAR} *= *{_SCALAR}(?: *[+−-] *{_SCALAR})*'
_PROSE_BOUNDARY=r'(?= *(?:$|[\r\n。！？，；]|[.,;!?](?![A-Za-z0-9_])|\[E[1-9]\d*\]|[（(] *单位[：:为是]))'
_NAMED_EQUATION=re.compile(
    r'(?:公式|关系式|方程|等式|算式|计算方法)(?:为|是)?[ :：]*'
    # A prose description may precede a parenthesized equivalent in the same clause.
    rf'(?:(?:[\u3400-\u9fff]{{1,64}} *)?(?P<open>[（(]) *(?P<wrapped>{_SIMPLE_EQUALITY}) *(?P<close>[)）])'
    rf'|(?P<bare>{_SIMPLE_EQUALITY}){_PROSE_BOUNDARY})')

def source_companion_images(source,chunks):
    """Display an explicitly referenced figure split into a neighbouring chunk.

    Restrict to the same book/version and cited page range. These assets never
    enter model evidence or support new claims merely by being displayed.
    """
    references=set(source.get('figure_ids') or [])
    result={}
    if not all(type(source.get(k)) is int for k in ('pdf_page_start','pdf_page_end')):return result
    for target in chunks:
        if target.get('chunk_id')==source.get('chunk_id'):continue
        if (target.get('book_id'),target.get('version'))!=(source.get('book_id'),source.get('version')):continue
        target_ids=set(target.get('figure_ids') or [])
        # A caption may itself cite a different figure. With several IDs its
        # own identity is ambiguous; do not reverse that reference into a match.
        identified=len(target_ids)==1 and bool(references.intersection(target_ids))
        start,end=target.get('pdf_page_start'),target.get('pdf_page_end')
        if type(start) is not int or type(end) is not int or not source['pdf_page_start']<=start<=end<=source['pdf_page_end']:continue
        for path in target.get('image_paths',[]):
            page_match=re.fullmatch(r'images/source_pdf_page_(\d{4,})\.png',path)
            is_page=page_match is not None and start==end==int(page_match.group(1))
            # The importer's retained whole-page fallback has no caption IDs.
            # Show it explicitly as a page, not an identified figure or a claim.
            if not identified and not is_page:continue
            result[path]={'chunk_id':target['chunk_id'],'pdf_pages':[start,end],
                'relation':'source_page' if is_page else 'referenced_same_page'}
    return result

def source_formula_blocks(chunk):
    """Recover only complete equation blocks whose stored source hash matches.

    Corpus v2 joins blocks with blank lines but strips math delimiters. Do not
    infer formulas from arbitrary prose, or transmit this duplicate payload to
    models: this helper belongs exclusively to the presentation branch.
    """
    parts={hashlib.sha256(part.encode('utf-8')).hexdigest():part
           for part in chunk.get('text','').split('\n\n') if part}
    result=[]
    for block in chunk.get('source_blocks',[]):
        if block.get('type')!='equation':continue
        digest=block.get('text_sha256');value=parts.get(digest) if isinstance(digest,str) else None
        if value is not None:
            entry={'latex':value,'pdf_page':block.get('pdf_page'),'text_sha256':digest}
            for key in ('locator_status','candidate_pdf_pages'):
                if key in block:
                    entry[key]=block[key]
            result.append(entry)
    return result

def _syntax_complete(value):
    """Reject common OCR truncation; this does not certify mathematical truth."""
    if len(value)-len(value.rstrip('\\')) & 1:return False
    if re.search(r'\^\s*\{[^{}]*\}\s*\^|_\s*\{[^{}]*\}\s*_',value):return False
    tokens=re.findall(r'\\[A-Za-z]+|\\.|[{}^_]|[^\s{}^_\\]',value)
    stack=[];environments=[];delimiters=0
    for n,token in enumerate(tokens):
        if token=='{':stack.append(n)
        elif token=='}':
            if not stack:return False
            stack.pop()
        elif token in ('^','_') and (n+1==len(tokens) or tokens[n+1] in ('}','^','_')):return False
        elif token==r'\left':delimiters+=1
        elif token==r'\right':
            delimiters-=1
            if delimiters<0:return False
    if stack or delimiters:return False
    for match in re.finditer(r'\\(begin|end)\s*\{([^{}]+)\}',value):
        action,name=match.groups()
        if action=='begin':environments.append(name)
        elif not environments or environments.pop()!=name:return False
    if environments:return False
    # KaTeX accepts unbraced single tokens as macro arguments. Count groups as
    # one argument, while rejecting end-of-input or another closing delimiter.
    arities={r'\frac':2,r'\dfrac':2,r'\tfrac':2,r'\binom':2,r'\overset':2,r'\underset':2}
    for n,token in enumerate(tokens):
        if token not in arities:continue
        cursor=n+1
        for _ in range(arities[token]):
            if cursor>=len(tokens) or tokens[cursor] in ('}','^','_'):return False
            if tokens[cursor]=='{':
                depth=1;cursor+=1
                while cursor<len(tokens) and depth:
                    depth+=(tokens[cursor]=='{')-(tokens[cursor]=='}');cursor+=1
                if depth:return False
            else:cursor+=1
    return True


def _formulas(text,skipped=None,eid=None,*,pattern=_MATH):
    if not isinstance(text,str):return
    for match in pattern.finditer(text):
        value=next(part for part in match.groups() if part is not None).strip()
        if (not value or len(value)>2000 or _UNSAFE.search(value) or '$$' in value
                or re.search(r'[\x00-\x08\x0b-\x1f]|<\s*(?:script|img|iframe)\b|javascript:|\]\s*\(',value,re.I)):continue
        # Reject malformed braces; this is a conservative presentation filter,
        # not a complete LaTeX parser or a scientific formula validator.
        depth=0
        for token in re.findall(r'\\.|[{}]',value):
            if token=='{':depth+=1
            elif token=='}':depth-=1
            if depth<0:break
        if depth==0 and _syntax_complete(value):yield value
        elif skipped is not None:skipped.append({'evidence_id':eid,'reason':'incomplete_formula'})

def _format_plain_equations(text):
    if '_' not in text:
        return text
    # Scope inference to plain answers. Leave Markdown, paths, URLs and
    # indented code to their own parsers; evidence markers are ordinary text.
    prose=re.sub(r'\[E[1-9][0-9]*\](?! *[(：:])', '', text)
    if (any(char in prose for char in '`[]<>$~/\\')
            or re.search(r'(?m)^(?: {4}| *\t)',prose)):
        return text

    def convert(match):
        value=match['wrapped'] or match['bare']
        if ('_' not in value or len(value)>240 or
                (match['open'] and (match['open'],match['close']) not in (('（','）'),('(',')')))):
            return match.group()

        def subscript(token):
            label=token[1]
            if len(label)>1 and not label.isdigit():
                label=r'\mathrm{'+label+'}'
            return '_{'+label+'}'

        latex=re.sub(r'_([A-Za-z0-9]+)',subscript,value.replace('Δ',r'\Delta '))
        return match.group().replace(value,r'\('+latex+r'\)',1)

    return _NAMED_EQUATION.sub(convert,text)


def format_answer_math(text):
    """Use Dify's explicit inline math syntax for recognizable model formulas."""
    def convert(match):
        inline=match.group('inline')
        if inline is not None:
            value=inline.strip()
            looks_mathematical=re.search(r'[=<>^_+*/]|\\[A-Za-z]',value) or re.fullmatch(r'[A-Za-z]',value)
            if looks_mathematical and list(_formulas('$$'+value+'$$'))==[value]:
                return r'\('+value+r'\)'
        return match.group()
    return _ANSWER_MARKUP.sub(convert,_format_plain_equations(text))


def _formula_entries(evidence,skipped):
    eid=evidence['id'];pages=evidence['pdf_pages']
    kind=evidence.get('locator_kind')
    for block in evidence.get('formula_blocks',[]):
        value=block.get('latex');page=block.get('pdf_page')
        if not isinstance(value,str) or hashlib.sha256(value.encode('utf-8')).hexdigest()!=block.get('text_sha256'):
            continue
        # A native document's page bucket is for storage. Only its explicitly
        # recorded candidates may be used to open a generated PDF view.
        location={'pdf_pages':list(pages),'locator_status':'unlocated'}
        if kind=='rendered_pdf_candidates':
            candidates=block.get('candidate_pdf_pages')
            recorded=evidence.get('candidate_pdf_pages')
            if (block.get('locator_status')=='candidate_only' and isinstance(recorded,list)
                and isinstance(candidates,list) and candidates and all(
                type(p) is int and pages[0]<=p<=pages[1] and p in recorded
                for p in candidates
            )):
                candidates=sorted(set(candidates))
                location={'pdf_pages':[candidates[0],candidates[-1]],'locator_status':'candidate_only',
                    'candidate_pdf_pages':candidates}
        elif kind in (None,'original_pdf_page','pdf_page') and not block.get('locator_status') and 'candidate_pdf_pages' not in block:
            if type(page) is not int or not pages[0]<=page<=pages[1]:continue
            location={'pdf_pages':[page,page],'locator_status':'source_block_page'}
        # Stored blocks may already include math delimiters.
        stripped=value.strip()
        if not ((stripped.startswith('$$') and stripped.endswith('$$')) or
                (stripped.startswith(r'\[') and stripped.endswith(r'\]'))):
            stripped='$$'+stripped+'$$'
        for latex in _formulas(stripped,skipped,eid):
            yield {'latex':latex,**location}
    for latex in _formulas(evidence.get('text',''),skipped,eid):
        yield {'latex':latex,'pdf_pages':list(pages),'locator_status':'unlocated'}


def build_supplements(bundle,cited_ids,root_for,registered_assets,origin,*,answer='',attached_pages=(),pdf_url_for=None):
    result={'images':[],'formulas':[],'skipped':[],'markdown':''}
    image_seen=set();formula_candidates={};image_pieces=[]
    for evidence in bundle:
        eid=evidence.get('id');pages=evidence.get('pdf_pages')
        if eid not in cited_ids or evidence.get('source_kind')=='user_upload':continue
        if not isinstance(eid,str) or not re.fullmatch(r'E[1-9]\d*',eid):continue
        if not isinstance(pages,list) or len(pages)!=2 or any(type(p) is not int or not 1<=p<=10000 for p in pages) or pages[0]>pages[1]:continue
        for entry in _formula_entries(evidence,result['skipped']):
            latex=entry['latex']
            previous=formula_candidates.get(latex)
            # Preserve first appearance order but prefer a stronger locator
            # across cited sources when the same formula is repeated.
            if previous is None or _FORMULA_LOCATION_RANK[entry['locator_status']]>_FORMULA_LOCATION_RANK[previous[0]['locator_status']]:
                formula_candidates[latex]=(entry,evidence)
        # A spanning chunk does not tell us which page contains its figure.
        already_shown=pages[0]==pages[1] and any(a.get('pdf_page')==pages[0]
            and a.get('book_ref')==evidence.get('book_ref') for a in attached_pages)
        if already_shown:continue
        for relative in evidence.get('image_paths',[]):
            if len(result['images'])>=2:break
            try:
                raw_root=root_for(evidence)
                if raw_root is None:continue
                root=Path(raw_root).resolve()
                if not isinstance(relative,str) or Path(relative).is_absolute():raise ValueError('Invalid relative asset')
                path=(root/relative).resolve()
                if root not in path.parents or path.suffix.lower() not in ('.png','.jpg','.jpeg','.webp'):raise ValueError('Asset escapes source')
                sha=registered_assets.get(path)
                if not isinstance(sha,str) or not re.fullmatch(r'[0-9a-f]{64}',sha):raise ValueError('Unregistered asset')
                if sha in image_seen:continue
                checked_asset_bytes(path,sha)
                image_seen.add(sha)
                item={'evidence_id':eid,'pdf_pages':list(pages),'sha256':sha,'visually_verified':False}
                companion=evidence.get('display_image_sources',{}).get(relative)
                if companion:item.update(source_chunk_id=companion['chunk_id'],pdf_pages=companion['pdf_pages'],display_relation=companion['relation'])
                else:item.update(source_chunk_id=evidence.get('chunk_id'),display_relation='cited_chunk')
                result['images'].append(item)
                label='引用资料原页' if item.get('display_relation')=='source_page' else '引用资料配图'
                if evidence.get('locator_kind')=='rendered_pdf_page':
                    item.update(source_kind=evidence.get('source_kind'),locator_kind='rendered_pdf_page')
                    label='CSV生成视图'
                elif evidence.get('locator_kind')=='rendered_pdf_candidates':
                    item.update(source_kind=evidence.get('source_kind'),locator_kind='rendered_pdf_candidates',
                        locator_status='candidate_only',candidate_pdf_pages=list(evidence.get('candidate_pdf_pages',pages)))
                    label='原文配图（生成PDF候选页待核验）'
                image_pieces.append(label+' ['+eid+']（供对照，未据此新增视觉结论）：\n\n!['+label+']('+origin.rstrip('/')+'/assets/'+sha+')')
            except (ValueError,OSError,KeyError,TypeError) as error:
                result['skipped'].append({'evidence_id':eid,'reason':type(error).__name__})

    body_formulas=set(_formulas(_CODE_SPAN.sub(' ',answer),pattern=_BODY_MATH)) if isinstance(answer,str) else set()
    formula_pieces=[];excerpts=0;links_only=0
    for latex,(entry,evidence) in formula_candidates.items():
        in_body=latex in body_formulas
        if (in_body and links_only>=2) or (not in_body and excerpts>=2):continue
        status=entry['locator_status']
        url=pdf_url_for(evidence) if pdf_url_for and status!='unlocated' else None
        if in_body and not url:continue
        item={'evidence_id':evidence['id'],**entry,'visually_verified':False}
        label='公式页待核验'
        if status=='source_block_page':
            label='PDF第'+str(entry['pdf_pages'][0])+'页（页序）'
        elif status=='candidate_only':
            candidates=entry['candidate_pdf_pages']
            page_label='、'.join(map(str,candidates[:8]))+('等'+str(len(candidates))+'页' if len(candidates)>8 else '')
            label='生成PDF候选页'+page_label+'（待核验）'
        if url:
            item['source_url']=url+'#page='+str(entry['pdf_pages'][0])
            label='['+label+']('+item['source_url']+')'
        result['formulas'].append(item)
        source_label='本次文档' if evidence.get('source_scope')=='temporary_document' else '教材'
        caption=source_label+'公式摘录 ['+evidence['id']+'] · '+label+'。符号与条件请对照原文。'
        if in_body:
            links_only+=1
            formula_pieces.append(caption)
        else:
            excerpts+=1
            formula_pieces.append(caption+'\n\n$$\n'+latex+'\n$$')
    pieces=formula_pieces+image_pieces
    if pieces:
        result['markdown']='\n\n相关图与公式（资料展示，不等于本轮已完成读图核验）：\n\n'+'\n\n'.join(pieces)
    return result
