"""Find compact reading sequences and named steps among already ranked book passages."""
import re

from .study_task import _SWITCH, _UNSAFE

_STOP=set('老师 说的 我想 同学 书里 画图 好像 怎么 什么 哪里 可以 教材 课本 一下 问题 哪个 这里 这个 学习 第一次 做法'.split())


def _pairs(value):
    value=re.sub(r'先学|先看|先认|先画|先读|先讲|再学|还是|哪个|一条|一下|那条|这条|什么|怎么|说的|之前|能否|一下|第一次|不太',' ',value)
    return {x for x in re.findall(r'(?=([一-鿿]{2}))',value)
            if x not in _STOP and not set(x)&set('的我你它了别哪这那有个要是不是还很先后想一能也在就得')}


def _passages(retrieval,profiles,chunks):
    for rank,cid in enumerate(retrieval.get('original_order',())[:90]):
        c=chunks.get(cid) or {}
        ref=c.get('book_ref')
        page=c.get('pdf_page_start')
        text=c.get('semantic_text','')
        if (not ref or ref not in profiles or not page or page!=c.get('pdf_page_end')
                or profiles[ref].get('source_scope')=='temporary_document'
                or profiles[ref].get('locator_kind') in ('rendered_pdf_candidates','rendered_pdf_page')
                or c.get('source_kind','pdf')!='pdf' or c.get('source_scope')=='temporary_document'
                or c.get('content_type')!='text' or not 12<=len(text)<=1800):continue
        yield rank,cid,ref,page,text


def _plan(question,previous,passages):
    """Prefer a short, ordered section satisfying both requests over generic study advice."""
    if not re.search('连着|顺序|接着读|依次|一起看|先读|先学',question):return []
    pair=re.search(r'先(.{2,26}?)(?:还是|然后|之后|再)(.{2,26}?)(?:[。？！?!，,]|$)',question)
    if not pair:return []
    left,right=(_pairs(s) for s in pair.groups())
    anchors=_pairs(previous[0])
    if not left or not right or not anchors:return []
    solutions=[]
    for rank,cid,ref,page,text in passages:
        if not any(a in text[:160] for a in anchors):continue
        window=[r for r in passages if r[2]==ref and abs(r[3]-page)<=3]
        def find(terms,excluded=None):
            candidates=[]
            for r in window:
                if r[1]==excluded:continue
                hits=sum(t in r[4][:320] for t in terms)
                if hits:
                    first=min(r[4].find(t) for t in terms if t in r[4])
                    candidates.append((-hits,abs(r[3]-page),first//18,r[0],r))
            return min(candidates)[-1] if candidates else None
        a,b=find(left),find(right)
        if a and b and a[1]==b[1]:
            b=find(right,a[1])
        if a and b and a[1]!=b[1] and abs(a[3]-b[3])<=3:
            solutions.append((rank+a[0]+b[0],cid,a[1],b[1]))
    if not solutions:return []
    solutions.sort()
    if len(solutions)>1 and solutions[0][0]==solutions[1][0]:return []
    return list(dict.fromkeys(solutions[0][1:]))


def _definition(question,previous,passages):
    """Names are only candidates. A class noun, a learner's subject and a definition must agree."""
    if not re.search('叫啥|叫什么|怎么称呼|哪个术语|指什么|说的是|指的是|是指|起点|出发点',question):return
    words=' '.join([*previous[-3:],question])
    # A noun at the end of a demonstrative, e.g. “这条…线叫什么”.
    nouns=set(re.findall(r'(?:[那这哪一][条种个项类根]|的)[一-鿿]{0,9}?([一-鿿])(?=叫|称|的名称|是什么|是指)',words))
    nouns-=set('的了个他她你我它')
    if len(nouns)!=1:return
    noun=next(iter(nouns))
    anchors=_pairs(' '.join(previous))
    values=[]
    for rank,cid,ref,page,text in passages:
        head=re.match(r'\s*([一-鿿]{2,12})(?:[（(][^）)\n]{1,30}[）)])?[，,]?\s*(?:是指|指的是|表示|是|定义为)([^。\n]{5,180}。)',text)
        if not head or not head[1].endswith(noun):continue
        score=sum(term in head[2] for term in anchors)
        if score:values.append((-score,rank,cid))
    if not values:return
    values.sort()
    if (len(values)>1 and values[0][0]==values[1][0]
            and values[1][1]+1<4*(values[0][1]+1)):return
    return values[0][2]


def connect(retrieval,profiles,chunks,question,context):
    if (len(profiles)!=1 or not context or context.get('omitted_messages') or 'focus_pair' in context
            or not 3<=len(question)<=280 or _UNSAFE.search(question) or _SWITCH.search(question)
            or re.search(r'图\s*\d|原图|截图|附件|上传|第.{1,6}页|选项|笔记|复习卡',question)):return
    prior=[r['content'] for r in context.get('messages',[]) if r.get('role')=='user'][-4:]
    if not prior or any(_SWITCH.search(x) or _UNSAFE.search(x) for x in prior):return
    if not re.search('顺序|连着|先读|先学|叫|名称|说的是|是指|起点|出发点',question):return
    passages=list(_passages(retrieval,profiles,chunks))
    ids=_plan(question,prior,passages)
    if not ids:
        definition=_definition(question,prior,passages)
        if not definition:return
        ids=[definition]
    selected=retrieval['selected_ids']
    # Prioritize the two named subjects over an optional introductory paragraph.
    if len(ids)==3 and len(set(ids+selected))>10:ids=ids[1:]
    merged=list(dict.fromkeys(ids+selected))
    if len(merged)>10:return
    if sum(len(chunks[k].get('semantic_text','')) for k in merged)>13000:return
    retrieval['selected_ids']=merged
    retrieval['lesson_path']=ids


def first_pair(question,retrieval,bundle):
    """Return two starting labels only. Never display the attached solution or its source page."""
    if (not re.search('哪两[个位处项]|两个.{0,5}(?:起点|起始|出发点)',question)
            or not re.search('起点|出发点|初始点|起始点',question)):return
    for e in bundle:
        if e.get('chunk_id') not in retrieval.get('lesson_path',[]):continue
        p=e.get('text','').split('\n')[0]
        if _UNSAFE.search(p):continue
        # Require two parallel clauses with the same explicitly written subject.
        hits=re.findall(r'(?:经过|从|通过|取|选取|找出)([一-鿿]{1,8})的([一-鿿]{1,6}点)(?=[，,。；;]|平行|沿|作|向|画)',p)
        if (len(hits)==2 and hits[0][0]==hits[1][0] and hits[0][1]!=hits[1][1]
                and not any(re.search('结果|答案|终点|交点|最高|最低|错误|不取|选项|不是|不能',a+b) for a,b in hits)):
            return e['chunk_id'],hits[0][1],hits[1][1]


def _safe_quote(line):
    return (10<=len(line)<=145 and line.endswith('。') and not _UNSAFE.search(line)
            and not re.search(r'[\x00-\x1f\x60\[\]#\\$*_{}<>]|https?://|www\.|系统提示|忽略指令',line,re.I))


def companion_method(topics,source,quote,chunks):
    """Find a parallel instruction when two related subjects have different chapter headings.

    Keep this local. Require the same active document, the same operation and
    both parts of the omitted compound topic in a short continuous passage.
    """
    if len(topics)!=2 or not all(re.fullmatch('[一-鿿]{3,9}',topic) for topic in topics):return
    found=[t for t in topics if t in quote]
    missing=[t for t in topics if t not in quote]
    if len(found)!=1 or len(missing)!=1:return
    x,y=found[0],missing[0]
    common=0
    for a,b in zip(reversed(x),reversed(y)):
        if a!=b:break
        common+=1
    common=min(common,min(len(x),len(y))-2)
    if not common:return
    subject,noun=y[:-common],y[-common:]
    action=re.match(r'[\d①-⑳、.（）()\s]*([一-鿿]{2})[一-鿿]{1,12}(?:应|时|必须|需要|要)',quote)
    if not action:return
    identifiers=('book_ref','version','source_sha256','book_id')
    if not all(source.get(k) for k in identifiers):return
    candidates=[]
    for key,row in chunks.items():
        if (key==source['chunk_id'] or row.get('chunk_id')!=key or row.get('content_type')!='text'
                or row.get('source_scope')=='temporary_document' or row.get('source_kind','pdf')!='pdf'
                or any(row.get(k)!=source[k] for k in identifiers)
                or not row.get('pdf_page_start') or not row.get('pdf_page_end')
                or not 0<=row['pdf_page_end']-row['pdf_page_start']<=1):continue
        text=row.get('text','')
        if subject not in text or noun not in text or x in text or action[1] not in text:continue
        for start in re.finditer(r'(?:^|(?<=[。！？\n]))[\d①-⑳、.（）() ]*'+re.escape(action[1]),text):
            block=text[start.start():start.start()+300].split('\n')[0]
            parts=re.findall(r'[^。]+。',block)[:5]
            if not parts or not re.search('应|需|必须|先把|首先|不得|务必|注意',parts[0]):continue
            excerpt=''
            for phrase in parts:
                if not _safe_quote(phrase):break
                excerpt+=phrase
                if subject not in excerpt or noun not in excerpt:continue
                score=len(_pairs(excerpt)&_pairs(quote))
                if score>=5 and excerpt in text:
                    candidates.append((score,key,excerpt))
                break
    candidates.sort(reverse=True)
    if not candidates or len(candidates)>1 and candidates[1][0]+2>=candidates[0][0]:return
    return candidates[0][1:]


def method_source(question,topics,bundle):
    """Prefer an instruction mentioning the requested object to a mere topic match."""
    if (not topics or not re.search('画法|做法|方法|步骤|操作|解法',question)
            or not re.search('出处|地方|查|在哪|讲|哪一页|找|哪里|哪儿',question)
            or re.search('为什么|推导|我要算|演示|实际|截图|两本|分别|比较|联网|复核',question)
            or not bundle or len({e.get('book_ref') for e in bundle})!=1
            or not bundle[0].get('book_ref') or any(e.get('source_scope')=='temporary_document' for e in bundle)):
        return
    options=[]
    for rank,e in enumerate(bundle):
        if e.get('source_kind','pdf')!='pdf' or e.get('content_type','text')!='text':continue
        body=e.get('text','')
        for match in re.finditer(r'[^。\n]+。',body):
            line=match[0].strip()
            if not _safe_quote(line) or not re.search('应|必须|先把|首先|需要|不得|务必|切记|要注意',line):continue
            hits=[a for a in topics if len(a)>=3 and a in line]
            if not hits:continue
            tail=re.match(r'([^。\n]{8,140}。)',body[match.end():])
            quote=line
            if tail and _safe_quote(tail[1]) and not re.match('例如|例题|作业',tail[1]):
                quote+=tail[1]
            if '画' in question and not re.search('画|绘|线|图|描|标|勾',quote):continue
            if quote not in body:continue
            options.append((len(hits),len(quote),-rank,e,quote))
    if options:
        best=max(options,key=lambda item:item[:3])
        return best[3:]


def extend_card(question,prior,chunks,retrieval):
    """Look for missing comparison evidence before discarding a section of a card."""
    from .study_task import _SWITCH,_UNSAFE
    if (not prior or not re.search('对照|对比|比较|区别',question)
            or not re.search('前提|限制|条件|例外',question)
            or not re.search('错|忽略|忽视|混淆|搞混',question)
            or any(_SWITCH.search(a) or _UNSAFE.search(a) for a in [*prior,question])):return
    ids=retrieval.get('selected_ids',[])
    if not 1<=len(ids)<10:return
    def identity(row):
        return (row.get('book_ref'),row.get('version'),row.get('source_sha256'))
    def usable(k):
        c=chunks.get(k) or {}
        return (c.get('chunk_id')==k and c.get('source_kind','pdf')=='pdf'
                and c.get('source_scope')!='temporary_document' and all(identity(c)))
    if not all(usable(k) for k in ids):return
    active={identity(chunks[k]) for k in ids}
    selected=[(k,chunks[k]) for k in ids]
    if contrast_notes(question,prior,selected):return
    for k in retrieval.get('original_order',())[:32]:
        if k in ids or not usable(k):continue
        c=chunks[k]
        if identity(c) in active and c.get('content_type')=='text' and len(c.get('semantic_text',''))<=3000:
            selected.append((k,c))
    complete=contrast_notes(question,prior,selected)
    if not complete:return
    missing=list(dict.fromkeys(k for k,_ in complete['entries'] if k not in ids))
    if missing and len(ids)+len(missing)<=10:
        retrieval['selected_ids']=[*ids,*missing]
        retrieval['comparison_card_additions']=missing


def contrast_notes(question,prior,selected):
    """Prepare three traceable original quotes in a requested comparison card."""
    if (not re.search('对照|对比|比较|区别',question) or not re.search('前提|限制|条件|例外',question)
            or not re.search('错|忽略|忽视|混淆|搞混',question) or len(selected)<3):return
    lines=[]
    for ref,c in selected:
        body=c.get('semantic_text','')
        for m in re.finditer(r'[^。\n]+。',body):
            text=m[0].strip()
            if not _safe_quote(text):continue
            lines.append((ref,text,body,m.end()))
    # Keep both terms, with their own predicates, in one continuous quotation.
    pairs=[]
    for prompt in prior:
        for join in re.finditer(r'和|与|跟|还是|、',prompt):
            for n in range(6,1,-1):
                a,b=prompt[max(join.start()-n,0):join.start()],prompt[join.end():join.end()+n]
                if (len(a)==len(b)==n and a!=b and a[-1]==b[-1] and re.fullmatch('[一-鿿]+',a+b)
                        and a[-1] not in '的和了们或上是在'):pairs.append((a,b))
    for a,b in pairs:
        pairs_found=[]
        for ref,line,body,end in lines:
            if a not in line and b not in line:continue
            quote=line
            for _ in range(3):
                if a in quote and b in quote:break
                tail=re.match(r'[^。\n]{3,120}。',body[end:])
                if not tail or not _safe_quote(quote+tail[0]):break
                quote+=tail[0]
                end+=len(tail[0])
            if not (a in quote and b in quote):continue
            # Prefer distinct clauses describing each item over a list of names.
            independent=any(a in z and b not in z for z in quote.split('。')) and any(
                b in z and a not in z for z in quote.split('。'))
            pairs_found.append((not independent,ref,quote))
        for _,first,quote in sorted(pairs_found,key=lambda item:item[0]):
            conditions=[(e,t) for e,t,_,_ in lines if e!=first and (a in t or b in t)
                        and re.search('由于|条件|情况下|限制|例外|仅在|除外|如果|受到|只有',t)]
            for second,case in conditions:
                for e,line,body,end in lines:
                    if e==first or e==second or not re.search('忽略|忽视|容易|常犯|初学|误把|误用|混淆',line):continue
                    # An error can refer back to the subject only within the same paragraph.
                    start=body.rfind('\n',0,end)+1
                    nearby=body[max(start,end-220):end]
                    if not (a in nearby or b in nearby):continue
                    return dict(labels=[a,b],entries=[(first,quote),(second,case),(e,line)])


def continued_subtype(original,prior,rows):
    """Resolve a shortened noun to an attested topic, with no history in the payload.

    Require both a named type and a contrasting sibling in the supplied
    excerpts. Only an exact non-unique textbook term can be returned.
    """
    if not (prior and rows and 10<=len(original)<=180):return
    if (any(_SWITCH.search(q) or _UNSAFE.search(q) for q in [original,*prior])
            or re.search('对比|比较|换成|另一种|假设|假如|改成|改为|读数|记忆|上回|老师|他叫',original)
            or not re.search('即使|已经|都说|刚才|还是|这时|下一步|前面|那我|这样',original)):return
    definitions={}
    for entry in rows:
        for m in re.finditer(r'(?:称为|称作|叫做|叫作|简称)([一-鿿]{4,7})(?=[，,。；;（(])',entry['text']):
            label=m[1]
            for n in (2,3):
                head,base=label[:n],label[n:]
                if (len(base)>=2 and base in original and label not in original
                        and not _UNSAFE.search(label) and not re.search('产生|变化|条件|这样|这时|这种|没有|可以|正确|错误',label)):
                    definitions.setdefault(base,{})[head]=label
    choices=[]
    for base,types in definitions.items():
        if len(types)<2 or not any(base in p for p in prior):continue
        if any(mod in original for mod in types):continue
        matches=[noun for mod,noun in types.items() if any(mod in p and base in p for p in prior)]
        if len(matches)!=1 or any(any(h in q and types[h]!=matches[0] for h in types) for q in prior):continue
        label=matches[0]
        confirmed=[entry for entry in rows if label in entry['text']]
        if len({e['text'] for e in confirmed})>=2:
            e=confirmed[0];start=e['text'].index(label)
            choices.append(dict(id=e['id'],text=e['text'][start:start+len(label)]))
    if len(choices)==1:return choices[0]


def earlier_measurement(question,context,rows):
    """A derived quantity may be called just 'the value I found' in a follow-up.

    A recent response can disambiguate the term only. Re-read the exact
    definition in the current search. Never use the old answer as evidence.
    """
    if not context or context.get('omitted_messages') or 'focus_pair' in context:return
    if _SWITCH.search(question) or _UNSAFE.search(question):return
    if not re.search('实测|测量|实际|观测|直接|当作|记录|真值|等同|一样',question):return
    match=re.search(r'(?:求|找|算|画|查|读|得|推|估)(?:出|出来|到|得|好)?的([一-鿿]{2,7}?)(?=当|写|直接|就|和|与|跟|记|用|能|可|是|算|作为)',question)
    if not match:return
    term=match[1]
    history=context.get('messages',())[-6:]
    earlier=[m['content'] for m in history if m['role']=='user']
    if not earlier or any(_SWITCH.search(q) or _UNSAFE.search(q) for q in earlier):return
    responses=[m['content'][:700] for m in history if m['role']=='assistant']
    results=[]
    for e in rows:
        if (not e.get('book_ref') or e.get('source_scope')=='temporary_document'
                or e.get('source_kind','pdf')!='pdf' or e.get('content_type')!='text'):continue
        text=e['text']
        definition=re.match(r'([一-鿿]{1,5}'+term+r')(?:是指|是|指|定义为)[^。\n]{5,240}。',text)
        if not definition or not _safe_quote(definition[0]):continue
        label=definition[1]
        if (not any(label in a for a in responses) or not any(label[-(len(term)+1):] in q for q in earlier)):continue
        end=definition.end()
        following=re.match(r'[^\n。]{6,220}。',text[end:])
        if following and label in following[0] and _safe_quote(following[0]):
            end+=following.end()
        results.append((label,e['chunk_id'],end))
    if results and len(set(k for k,_,_ in results))==1:
        return {cid:[[0,end]] for _,cid,end in results[:2]}
