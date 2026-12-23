"""Small-model claims contract, validated in UI-20261015-001 fixed inputs.

Citation syntax is checked here; a legal ID does not certify factual support.
The original evidence guard remains the final output gate.
"""
from .evidence import validate_answer
import re

OLD_OUTPUT_CONTRACT='输出JSON对象：{"status":"answered|partial|insufficient|clarify","answer":"简洁中文Markdown答案"}。'
CLAIMS_OUTPUT_CONTRACT=('输出JSON对象：{"status":"answered|partial|insufficient|clarify","claims":[{"text":"简洁中文事实或证据不足说明","evidence_ids":["E1"]}]}。'
    '每个主要事实分别作为一项claim；text不写引用标记，引用放在该项evidence_ids中，只能使用实际支持该项的已有E编号。'
    'answered或partial的每项claim必须有证据编号；insufficient或clarify的无证据说明允许evidence_ids为空数组。')
CLAIMS_STATUS_RULE=('状态判据：若当前证据缺少所求事实或实际观测数据，使用insufficient；'
    '只有用户提问本身确有多义、且必须由用户补充才能确定问题含义时才使用clarify。不能用引导用户换问题代替缺证据。')


def local_evidence_context(query,bundle,reference_edges,visual):
    """Avoid expanding a definition into unasked visual-table details.

    Only image tables newly added by reference traversal are deferred, never
    direct retrieval hits. The original bundle is unchanged for online rescue.
    """
    if visual or not re.search('什么是|是什么|定义|概念|分类|类型|哪几种|哪四种|有哪些',query):
        return bundle,[]
    targets={edge['to'] for edge in reference_edges}
    deferred=[e['id'] for e in bundle if e['chunk_id'] in targets and e.get('content_type')=='table' and e.get('image_paths')]
    return [e for e in bundle if e['id'] not in deferred],deferred


def local_system(system):
    if system.count(OLD_OUTPUT_CONTRACT)!=1:raise ValueError('Local answer contract missing or duplicated')
    return system.replace(OLD_OUTPUT_CONTRACT,CLAIMS_OUTPUT_CONTRACT+CLAIMS_STATUS_RULE,1)


def local_answer_schema(allowed_ids):
    evidence={'type':'array','items':{'type':'string','enum':list(allowed_ids)}} if allowed_ids else {'type':'array','maxItems':0,'items':{'type':'string'}}
    return {'type':'object','properties':{
        'status':{'type':'string','enum':['answered','partial','insufficient','clarify']},
        'claims':{'type':'array','minItems':1,'items':{'type':'object','properties':{
            'text':{'type':'string'},'evidence_ids':evidence},
            'required':['text','evidence_ids'],'additionalProperties':False}}},
        'required':['status','claims'],'additionalProperties':False}


def canonical_answer(raw,allowed_ids):
    if not isinstance(raw,dict) or set(raw)!={'status','claims'}:raise ValueError('Invalid claims output fields')
    claims=raw['claims']
    if not isinstance(claims,list) or not claims:raise ValueError('Claims output requires a nonempty claims list')
    rendered=[];all_ids=[]
    for claim in claims:
        if not isinstance(claim,dict) or set(claim)!={'text','evidence_ids'}:raise ValueError('Invalid claim fields')
        text,ids=claim['text'],claim['evidence_ids']
        if not isinstance(text,str) or not text.strip():raise ValueError('Empty claim text')
        if not isinstance(ids,list) or not all(isinstance(cid,str) for cid in ids) or not set(ids)<=set(allowed_ids):
            raise ValueError('Claim contains unknown evidence citations')
        if raw['status'] in ('answered','partial') and not ids:raise ValueError('A factual claim requires citations')
        ids=list(dict.fromkeys(ids))
        if re.search(r'[\x00-\x09\x0b-\x1f]',text):
            raise ValueError('Unexpected control character in claim')
        paragraph=text.strip()+(' '+''.join('['+cid+']' for cid in ids) if ids else '')
        # One claim cannot borrow the valid citation of another claim.
        validate_answer({'status':raw['status'],'answer':paragraph,'evidence_ids':ids},allowed_ids)
        rendered.append(paragraph);all_ids.extend(ids)
    return validate_answer({'status':raw['status'],'answer':'\n\n'.join(rendered),
        'evidence_ids':list(dict.fromkeys(all_ids))},allowed_ids)


def parse_local_claims(content):
    """Decode local structured output. Never repair keys, citations or broken JSON."""
    import json
    try:
        return normalize_claim_math(json.loads(content))
    except json.JSONDecodeError as exc:
        if not exc.msg.startswith('Invalid \\escape') or len(content)>48000:raise
        # JSON escaping is commonly missed inside display math. Restrict
        # recovery to known TeX control words in a closed inline formula.
        commands=re.compile(r'(?<!\\)\\(?:frac|partial|nabla|theta|rho|omega|Delta|delta|times|cdot|'
                            r'sqrt|zeta|alpha|beta|phi|sin|cos|approx|left|right|mathrm|text)(?![a-zA-Z])')
        count=0
        def math(m):
            nonlocal count
            part=m.group()
            if part.count('{')!=part.count('}'):return part
            fixed,n=commands.subn(lambda v:'\\'+v.group(),part)
            count+=n
            return fixed
        def claim(m):
            return re.sub(r'(?<![\\$])\$(?!\$)[^$"\n\r]{1,500}\$(?!\$)',math,m.group())
        updated=re.sub(r'(?<!\\)"text"\s*:\s*"[^"\n\r]{0,4000}"',claim,content)
        if not count:raise
        raw,n=normalize_claim_math(json.loads(updated))
        return raw,count+n


def normalize_claim_math(raw):
    """Only undo known JSON control escapes inside closed inline math.
    Keep the generator's raw output separate. Never edit references or statuses.
    """
    if not isinstance(raw,dict) or not isinstance(raw.get('claims'),list):
        return raw,0
    changed=0
    tokens={'\frac{':r'\frac{','\text{':r'\text{','\theta':r'\theta','\beta':r'\beta',
            '\times':r'\times','\rho':r'\rho','\rightarrow':r'\rightarrow','\bar{':r'\bar{','\boldsymbol{':r'\boldsymbol{','\nabla':r'\nabla'}
    commands=re.compile('|'.join(re.escape(t)+(r'(?![A-Za-z])' if not t.endswith('{') else '') for t in tokens))
    def fix(m):
        nonlocal changed
        part=m[0]
        if part.count('{')!=part.count('}') or len(part)>500:return part
        updated,n=commands.subn(lambda x:tokens[x[0]],part)
        if not n or re.search(r'[\x00-\x1f]',updated):return part
        changed+=n
        return updated
    result=[]
    for item in raw['claims']:
        if isinstance(item,dict) and isinstance(item.get('text'),str):
            value=re.sub(r'(?<![\\$])\$(?!\$)(?:[^$\n]|\n(?=abla(?![A-Za-z]))){1,500}\$(?!\$)',fix,item['text'])
            item={**item,'text':value}
        result.append(item)
    return ({**raw,'claims':result} if changed else raw),changed
