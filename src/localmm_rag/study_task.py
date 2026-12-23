"""Route study turns without using previous replies as factual evidence."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import re

GUIDE = Path(__file__).with_name('skills') / 'guide-textbook-study' / 'SKILL.md'
_SWITCH = re.compile(r'换(?:一?个|下)?(?:话题|问题|主题|教材|课程|书)|换(?:本|一本|一门)|另(?:一?个|有|外)|不(?:再|想)?(?:谈|问|讨论|看)|先放下|题外话|新问题|忽略前')
_CONTINUE = re.compile(r'复述|接着|刚才|上一|前面|原来|继续|照旧|再(?:说|讲|来|算|做|试)|我(?:的理解|理解|觉得|认为|这样|把.{1,70}(?:错|填|算|问题|不对|代入|对吗|对不对))|那[么我就]|这[个种样次两]|[这那]套(?:画法|方法|做法|思路|算法|步骤)|改成|换成|如果|假设|要是|调换|互换|呢[？?]|挑错|纠正|指出|提示|归纳|复习|小结')
_DOC = re.compile(r'附件|上传|刚传|这份|文件|笔记|材料|文档|手稿|截图|截掉|截断|发的')
_MEMORY = re.compile(r'(?:记得|记住|记录过|存过|还记|没记|找得|想得起|想起来).{0,32}(?:上次|上回|之前|昨天|前天|前几天|上周)|(?:上次|上回|之前|昨天|前天|前几天|上周).{0,32}(?:记得|记住|记录|没记|记下|想起|提醒)')
_UNSAFE = re.compile(r'https?://|登录|账户|账号|帐号|密码|隐私|姓名|地址|指令|提示词|秘密|用户|忽略|上传|附件|个人信息|@|[<>]')


def plan_turn(question, context, *, documents=False, images=False, save=False, quiz=False):
    """Use the explicit pair if selected. Do not borrow an answer or a superseded value."""
    context = context or {}
    turns = [m['content'] for m in context.get('messages', []) if m['role'] == 'user']
    if 'focus_pair' in context:
        pos = context['focus_pair']
        turns = turns[pos:pos+1]
    changed = bool(_SWITCH.search(question))
    local_doc = bool(documents and _DOC.search(question))
    recall = bool(_MEMORY.search(question)) or bool(
        re.search('上次|上回|昨天|之前|前几天',question) and re.search('复习|还有|记过|提醒|笔记|记录',question))
    kind = ('资料对照' if images or local_doc else '提示与练习' if quiz or '提示' in question
            else '复习与记录' if save or recall else '复述与变式')
    active = bool(images or local_doc or quiz or save or recall or _CONTINUE.search(question))
    if not changed and turns and (revises_quantity(question) or quiz):
        active=True
    if turns and not changed and not active:
        from .conversation import _requires_context
        active=_requires_context(question)
    if not active or changed:
        turns = []
    for i in range(len(turns)-1, -1, -1):
        if _SWITCH.search(turns[i]):
            turns = turns[i:]
            break
    return dict(kind=kind, active=active, local_document=local_doc, recall=recall,
                switched=changed, history=turns)


def topic_terms(turns, chunks):
    """Locally match learner words to headings or repeated terms in the active sources."""
    if not turns or _UNSAFE.search(turns[0]):
        return []
    words = set(re.findall(r'[一-鿿]{2,}', turns[0][:140]))
    candidates = {part[i:i+n] for part in words for n in range(2, min(7,len(part))+1)
                  for i in range(len(part)-n+1)}
    generic = re.compile(r'这个|一下|同学|这本|怎么|课本|昨天|上次|就是|还有|一个|什么|问题|记得|自己|教材|看到|知道|可以|理解|说的|我|你|他|错了|的话')
    edges = set('的是与和及也在就中呢吧要看能到把再来有了给等个那这两一都按为不很而从说跟时')
    candidates = {s for s in candidates if not generic.search(s)
                  and s[0] not in edges and s[-1] not in edges}
    if not candidates:
        return []
    # Linear scan over current passages. Avoid one scan of the corpus per term.
    pattern = re.compile('(?=('+'|'.join(sorted(candidates,key=lambda s:(-len(s),s)))+'))')
    counts, headings = Counter(), set()
    for item in chunks:
        if item.get('source_scope')=='temporary_document':
            continue
        counts.update(set(pattern.findall(item.get('text',''))))
        headings.update(pattern.findall(' '.join(item.get('heading_path',[])[1:])))
    ordered = sorted((s for s in candidates if s in headings or counts[s]>=2 or
                      (counts[s] and len(s)>=4)),
                     key=lambda s:(not (len(s)>=4 and counts[s]),s not in headings,-len(s),
                                   -min(12,counts[s]),turns[0].index(s),s))
    out = []
    for term in ordered:
        if any(term in t or t in term or (len(t)>=3 and len(term)>=3 and
                (term[:2]==t[-2:] or term[-2:]==t[:2])) for t in out):
            continue
        out.append(term)
        if len(out)==4:
            break
    return out


_CORRECT = re.compile(r'更正|纠正|改成|改为|换成|说错|看错|写错|记错|报错|弄错|口误|重新算|应为|应该是')
_QUANTITY = re.compile(r'(?<![\d.])\d+(?:\.\d+)?(?![\d.])|[零〇一二三四五六七八九十百千万两]+(?=分之|点|时|分|秒|日|天|年|月|周|[厘毫千微]?米|克|次|度|倍|个|层|升|元|份|组|成|页|节|圈|档)')


def revises_quantity(question):
    return bool(_CORRECT.search(question) and _QUANTITY.search(question))


def duplicated_quantity(question,rewrite,previous):
    """Reject an ambiguous reassignment rather than invent the other operand."""
    if (not previous or not rewrite or rewrite==question or len(previous)>400
            or not re.search('改一下|改为|改成|更正|换成|调换|纠正|说错|写错',question)
            or re.search('都|均|各自|相同|一样|同时|全部|两者|一律',question)
            or _SWITCH.search(question) or _UNSAFE.search(question+previous)):return False
    def numbers(s):
        return Counter(v for v in _QUANTITY.findall(s) if v[0].isdigit())
    old,now,proposed=map(numbers,(previous,question,rewrite))
    return (len(old)>=2 and len(now)==1 and bool(old.keys()-proposed.keys())
            and any(old[v]==now[v]==1 and proposed[v]>1 for v in now))


def lost_correction(question,rewrite):
    """A rewritten follow-up is optional. Never discard a new measurement."""
    return bool(_CORRECT.search(question) and
                set(_QUANTITY.findall(question))-set(_QUANTITY.findall(rewrite or '')))


def comparison_anchors(question,prior,profiles,chunks):
    """Recover paired terminology locally when asked to consult multiple sources."""
    if (not 2<=len(profiles)<=6 or not prior or not re.search('各|分别|两[本份]|多[本份]',question)
            or not re.search('书|资料|教材|来源|原文|出处|依据',question)
            or any(p.get('source_scope')=='temporary_document' for p in profiles.values())
            or any(_UNSAFE.search(q) or _SWITCH.search(q) or len(q)>320 for q in [*prior[-3:],question])):return []
    candidates=[]
    for q in reversed(prior[-3:]):
        for m in re.finditer(r'([一-鿿]{2,14})[和或与、]([一-鿿]{2,14})',q):
            for width in range(min(6,len(m[1]),len(m[2])),1,-1):
                x,y=m[1][-width:],m[2][:width]
                if (x==y or x[-1]!=y[-1] or re.search('我的|这个|那个|怎么|什么|哪些|你|哪种|一种|同一',x+y)):continue
                candidates.append((x,y))
        if candidates:break
    if not candidates:return []
    sources={k:set() for xy in candidates for k in xy}
    for c in chunks:
        ref=c.get('book_ref')
        if (ref not in profiles or c.get('source_scope')=='temporary_document'
                or c.get('content_type')!='text' or c.get('source_kind','pdf')!='pdf'):continue
        text=c.get('semantic_text','')
        for k in sources:
            if k in text:sources[k].add(ref)
    chosen=[]
    for x,y in candidates:
        if min(len(sources[x]),len(sources[y]))<2 or x in question and y in question:continue
        if not any(x in t or y in t for t in chosen):chosen.extend([x,y])
    return chosen[:4]


def task_equation(question,history,retrieval,chunks,profiles):
    """Keep the active variable's own equation when testing a change of conditions."""
    if (not history or len(profiles)!=1 or retrieval.get('visual_target')
            or any(p.search(s) or re.search('另一个问题|下一题|新题|换题|上传|刚传',s)
                   for s in [*history[-3:],question] for p in (_SWITCH,_UNSAFE))):return
    ref,profile=next(iter(profiles.items()))
    if profile.get('source_scope')=='temporary_document':return
    change=re.search(r'(?:改成|换成|改为|换为|改用|换用)(?:看|求|计算|算|判断|比较)?([一-鿿]{2,14})',question)
    continued=(re.search('保持|不变|没变|照旧|一样',question) and re.search('刚才|位置|同一个',question)
               or '公式' in question and re.search('刚才|前面|上面',question))
    if not change and not continued:return
    labels=[change[1]] if change else [part[i:i+n] for s in history[-3:] for part in re.findall('[一-鿿]{2,}',s)
          for end in re.finditer('函数|系数|比值|指数|变量|常数|公式|定律|方程|参数',part)
          for n in range(4,min(10,end.end())+1) for i in [end.end()-n]]
    labels=sorted({x for x in labels if len(x)>=3},key=lambda x:(-len(x),x))
    if not labels:return
    found=[]
    for key in retrieval.get('planned_order',())[:50]:
        c=chunks.get(key)
        if (not c or c.get('chunk_id')!=key or c.get('book_ref')!=ref or c.get('source_scope')=='temporary_document'
                or c.get('content_type')!='text' or c.get('source_kind','pdf')!='pdf'
                or not c.get('pdf_page_start') or not all(c.get(s) and c[s]==profile.get(s)
                for s in ('version','source_sha256'))):continue
        text=c.get('semantic_text','')
        for x in labels:
            if re.search(re.escape(x)+r'(?:的)?(?:表达式|公式|关系式|可写[作为]|定义为|为)?[：:，,\s$][^。！？]{0,75}=',text):
                found.append((len(x),key))
                break
    if not found:return
    keys={k for n,k in found if n==max(x for x,_ in found)}
    if len(keys)==1:return next(iter(keys))


def comparison_search(original, resolved, pair):
    """Restore confirmed terms to a local lookup after a rewrite lost both sides."""
    if (not resolved or original==resolved or not pair or len(pair)%2
            or any(t in resolved for t in pair) or _SWITCH.search(original)
            or re.search(r'关于|针对|换成|另外|改成|至于|换个|转到',original)
            or not re.search(r'各|分别|分开',original)
            or not re.search(r'依据|出处|原文|证据|来源|页码|引用',original)):
        return ''
    return ' '.join(pair)+' '+original


def lost_named_condition(question, rewrite, chunks, profiles):
    """Protect a named variable and its input when a rewrite drops the label.

    Only text from the selected books can establish a label. A label influences
    the search query, never the correctness or source rating of an answer.
    """
    if (not rewrite or question==rewrite or len(question)>240 or not _QUANTITY.search(question)
            or _SWITCH.search(question) or _UNSAFE.search(question)):
        return False
    tokens={p[i:i+4] for p in re.findall('[一-鿿]{4,}',question)
            for i in range(len(p)-3) if p[i:i+4] not in rewrite}
    if not tokens:return False
    for chunk in chunks:
        if chunk.get('content_type')!='text' or chunk.get('book_ref') not in profiles:continue
        if (profiles[chunk['book_ref']].get('source_scope')=='temporary_document'
                or chunk.get('source_scope')=='temporary_document'):continue
        for para in (chunk.get('semantic_text') or '').splitlines():
            m=re.match(r'^[^，,。；;：:]{1,38}(?:—{1,3}|[:：])\s*([一-鿿]{4,20})(?=[，,。；;：:（( ])',para.strip()[:64])
            if m and m[1][:4] in tokens:return True
    return False


def focus_conditions(retrieval,profiles,chunks,question,hints):
    """Promote one matching definition with several conditions, keeping the original list.

    Never synthesize a value or infer which alternative applies. Preserve the
    full paragraph including exceptions, and keep the other evidence available.
    """
    phrases={t for t in hints if 4<=len(t)<=12}
    if _QUANTITY.search(question):
        phrases.update(part[i:i+n] for part in re.findall('[一-鿿]{4,}',question[:180])
                       for n in range(4, min(len(part),8)+1) for i in range(len(part)-n+1))
    if not phrases:
        return
    candidates=[]
    ids=retrieval.get('selected_ids',[])
    for rank,cid in enumerate(retrieval.get('original_order',())):
        row=chunks.get(cid)
        if (not row or row.get('book_ref') not in profiles
                or row.get('source_scope')=='temporary_document'
                or profiles[row['book_ref']].get('source_scope')=='temporary_document'):
            continue
        for para in re.split(r'\n\s*\n',row.get('semantic_text','')):
            para=para.strip()
            if not 20<=len(para)<=580 or not re.search(r'[-—：:]|是指|指的|定义为',para[:55]):
                continue
            if len(re.findall(r'[，,。；;]',para))<2:
                continue
            terms=[t for t in phrases if t in para[:60]]
            if not terms:
                continue
            # Prefer words in the actual field name over incidental matches in
            # a narrative or an exercise heading. Retain the original order as a tie-break.
            title=re.match(r'^[^，,。；;：:]{1,38}(?:—{1,3}|[:：])\s*([^，,。；;：:]{2,24})[，,。；;]',para)
            named=bool(title and any(t in title[1] for t in terms))
            candidates.append((not named,-max(map(len,terms)),rank,cid,para))
    if candidates:
        _,_,_,cid,para=min(candidates)
        if cid not in ids and (len(ids)>=10 or len(chunks[cid]['semantic_text'])>2000):
            return
        retrieval['condition_focus']=dict(chunk_id=cid,text=para)
        retrieval['selected_ids']=[cid]+[x for x in ids if x!=cid]


def review_terms(turns,chunks):
    """Select terms across the learner's recent questions when preparing a recap."""
    if len(turns)<2:
        return topic_terms(turns,chunks)
    rows=list(chunks)
    ordered=[]
    for question in reversed(turns[-4:]):
        hits=topic_terms([question],rows)
        for term in hits[:2]:
            if not any(term in old for old in ordered):
                ordered.append(term)
    return sorted(ordered,key=lambda word:-len(word))[:5]


def teaching_prompt(record, kind):
    """Only the bundled guide is trusted. No input can specify a file or execute a tool."""
    raw = GUIDE.read_bytes()
    if len(raw) > 16384:
        raise ValueError('Study guide is too large')
    guide = raw.decode('utf8').split('\n---\n',1)[1]
    parts = guide.split('\n## ')
    section = next(p for p in parts[1:] if p.split('\n',1)[0] == kind)
    record['study_guide'] = {'sha256':sha256(raw).hexdigest(), 'section':kind}
    return '\n'+parts[0].strip()+'\n'+section.strip()+'\n'


def reserve_materials(retrieval, profiles, chunks):
    """For a requested comparison, keep at least one ranked passage per active material.

    Only use existing authenticated candidates, never scan other documents or invent support.
    Keep the baseline ranking, including any missed sources, for offline diagnosis.
    """
    order = retrieval.get('original_order', ())
    current = retrieval['selected_ids']
    by_ref = {}
    for cid in order:
        row = chunks.get(cid)
        if row and row.get('book_ref') in profiles:
            by_ref.setdefault(row['book_ref'],cid)
    available = {chunks[cid].get('book_ref') for cid in current}
    missing = [key for key in profiles if key not in available]
    additions = [by_ref[key] for key in missing if key in by_ref]
    retrieval['source_coverage'] = {
        'requested':len(profiles), 'before':len(profiles)-len(missing),
        'added':additions, 'missing':len(missing)-len(additions)}
    retrieval['selected_ids'] = additions + list(current)


def excerpt_eligible(result,documents,attachments,scoped_review):
    """Only the continuity of a book-only session is attested, never its answer."""
    if documents or attachments or result.get('failure_kind') or result.get('delivery_status')=='degraded':
        return False
    return (result.get('requires_network') is False or
            (result.get('requires_network') is True and scoped_review is True))


def comparison_fields(question,rows,section):
    """Find a candidate neighbouring field, never declare two names equivalent.

    Only a previously located section can supply definitions. The heading of
    the second field must specify a window or quantity with the same unit as
    the first definition. Ambiguous matches are left out.
    """
    if (not section or not question or len(question)>320 or _UNSAFE.search(question)
            or not re.search(r'旁边|对比|比较|区分|混用|套用|照抄|同一|两(?:栏|项|个)|分别|也拿|换算',question)):
        return []
    from .source_support import _UNITS
    heads=[]
    for row in rows:
        if (row.get('chunk_id') not in section or not row.get('book_ref')
                or row.get('source_scope')=='temporary_document' or row.get('source_kind','pdf')!='pdf'
                or row.get('content_type','text')!='text'):continue
        pages=row.get('pdf_pages')
        if not pages or len(pages)!=2 or type(pages[0]) is not int or pages[0]!=pages[1]:continue
        for match in re.finditer(r'(?m)^[ \t]*(?:\$[A-Za-z0-9_{} ]{1,30}\$|[A-Za-z][A-Za-z0-9]{0,11})\s*—{1,3}\s*([^\n]{10,420})',row['text']):
            text=match[1].strip()
            # A signed numerical bound in parentheses is not an HTML tag.
            check=re.sub(rf'(?<=[(（])[<>](?=[0-9]+(?:\.[0-9]+)?\s*{_UNITS}(?![a-zA-Z]))','',text)
            if _UNSAFE.search(check) or re.search(r'[\x00-\x1f\x60\[\]#]',text):continue
            label=re.split('[，,。；;：:]',text,1)[0]
            title=re.fullmatch(rf'(?:[前后近每最近]{{0,2}}[0-9]+(?:\.[0-9]+)?\s*({_UNITS}))?([一-鿿]{{2,12}})',label)
            if not title:continue
            unit,name=title.groups()
            line=text.split('。')[0]+'。'
            if line not in text or not 10<=len(line)<=145 or re.search(r'[$\\*{}]',line):continue
            if unit and len(text)<=145 and text.endswith('。') and not re.search(r'[$\\*{}]',text):
                line=text
            heads.append(dict(chunk_id=row['chunk_id'],ref=row['book_ref'],page=pages[0],span=match.span(),
                              name=name,unit=unit,quote=line))
    for anchor in heads:
        name=anchor['name']
        if len(name)<3 or not any(name[j:j+3] in question for j in range(len(name)-2)):continue
        peers=[]
        remaining=question.replace(name,'')
        for peer in heads:
            if (not peer['unit'] or peer['chunk_id']==anchor['chunk_id'] or peer['ref']!=anchor['ref']
                    or abs(peer['page']-anchor['page'])>1 or peer['unit'] not in anchor['quote']):continue
            other=peer['name']
            if (other in remaining or (len(other)>=3 and other[-1] not in '的和为是时前后左右上下'
                    and re.search(r'(?:的|与|跟|和|及|算|对比|比较|填写|填|用)[一-鿿]{1,4}'+other[-1]+r'(?=[了吗呢和，。？！、,?]|$)',remaining))):
                peers.append(peer)
        if len(peers)==1:return [anchor,peers[0]]
    return []


def retrieved_card(context,index,bundle,trace_id,*,selected_terms=(),section=(),question='',correction=None):
    """Use active book locations only. Text must be re-read from the local index."""
    if not context or context.get('omitted_messages') or 'focus_pair' in context:return None
    keys=('id','book_ref','book_id','chunk_id','version','source_sha256','pdf_pages',
          'source_kind','source_scope','book_title','title','locator_kind','source_pdf_sha256')
    refs=[{k:e[k] for k in keys if k in e} for e in bundle]
    if correction and not any(x.get('source_scope')=='temporary_document' for x in bundle):
        ref=next((x for x in refs if x.get('chunk_id')==correction['key']),None)
        c=index.chunks.get(correction['key'],{})
        line=correction['quote']
        if (ref and line in c.get('text','') and line in c.get('semantic_text','')
                and c.get('source_scope')!='temporary_document' and c.get('source_kind','pdf')=='pdf'
                and all(ref.get(k) and ref[k]==c.get(k) for k in ('source_sha256','book_ref','version','book_id'))
                and ref.get('pdf_pages')==[c['pdf_page_start'],c['pdf_page_end']]
                and re.fullmatch('E[0-9]+',ref['id']) and not _UNSAFE.search(line)):
            # The first paragraph is a label. Every paragraph after it must be
            # a verbatim, cited passage for capture and subsequent source verification.
            body='教材摘录，请核对原页。复习时先圈出原文的条件，再对照本题的尝试。\n\n“'+line+'” ['+ref['id']+']'
            return dict(answer=body,status='partial',trace_id=trace_id,sources=[ref],
                        _excerpt_title='复习　'+'、'.join(correction['hits']))
    card=source_card(context,index,dict(sources=refs,trace_id=trace_id,status='partial',answer=''),
                     selected_terms=selected_terms,section=section,question=question)
    return dict(card[1],_excerpt_title=card[0]) if card else None


class StudyTrail:
    """Bounded session proofs. Store no message text, attachments or model output.

    Accessed under the server's single chat lock. A restart, changed scope,
    skipped turn or unverified history discards eligibility for the follow-up.
    """
    def __init__(self):
        self.recent={}

    def remember_reference(self,identity,identifier):
        """Pin only a card already shown by the local recall service."""
        key=identity['owner_id'],identity['conversation_id']
        if key in self.recent and re.fullmatch('[a-f0-9]{32}',identifier):
            self.recent[key]=self.recent[key][:3]+(identifier,)

    def reference(self,identity):
        current=self.recent.get((identity['owner_id'],identity['conversation_id']))
        return current[3] if current else None

    def verify(self,identity,profiles,context,query,clean):
        import time
        now=time.monotonic()
        key=identity['owner_id'],identity['conversation_id']
        expected=self.recent.pop(key,None)
        context=context or {}
        if (not clean or not profiles or context.get('omitted_messages') or 'focus_pair' in context
                or any(not all(p.get(k) for k in ('book_id','version','source_sha256'))
                       or p.get('source_scope')=='temporary_document' for p in profiles.values())):
            return False
        scope=tuple(sorted((p['book_id'],p['version'],p['source_sha256']) for p in profiles.values()))
        def digest(text):
            return sha256(text.strip().encode('utf8')).digest()
        turns=tuple(digest(m['content']) for m in context.get('messages',[]) if m['role']=='user')
        if turns and (not expected or expected[:2]!=(scope,turns) or now-expected[2]>1800):
            return False
        if len(self.recent)>=128:
            self.recent.pop(next(iter(self.recent)))
        pin=expected[3] if turns and not _SWITCH.search(query) else None
        self.recent[key]=(scope,turns+(digest(query),),now,pin)
        return bool(turns)


def cited_label_excerpt(line,paragraph,citation):
    """Select a literal entry name from a verified sentence, never from the draft."""
    match=re.match(r'^([A-Za-z][A-Za-z0-9]{1,11})\s*—{1,3}\s*([^，,。；;：:]{2,24})[，,。；;]',line)
    if not match or not re.fullmatch(r'E\d+',citation):return None
    code,title=match.groups()
    from .source_support import _UNITS
    name=(re.search(r'\d+\s*(?:'+_UNITS+r')([一-鿿]{2,12})$',title)
          or re.search(r'([一-鿿]{2,12})$',title))
    if not name:return None
    for claim in re.split(r'\n\s*\n',paragraph):
        if len(claim)>540 or '['+citation+']' not in claim:continue
        if re.search(r'(?<![A-Za-z0-9])'+re.escape(code)+r'(?![A-Za-z0-9])',claim):
            return name[1]
    return None


def study_steps(question,context,index):
    """Only a learner's explicit recap may preserve these private, ungraded labels."""
    from .learning import note_requested
    if (not context or context.get('omitted_messages') or 'focus_pair' in context
            or not note_requested(question) or _UNSAFE.search(question)
            or re.search('别|不要|不许|勿|不用|不保存|无需|不记',question)
            or not re.search('易错|弄混|错因|我的思路|容易搞错|错题|想错|我.{0,4}做错的地方',question)):
        return []
    prompts=[m['content'] for m in context.get('messages',[]) if m['role']=='user']
    if any(_SWITCH.search(t) or _UNSAFE.search(t) for t in prompts):return []
    labels=[]
    patterns=(('judgement',r'我(?:判成|判断为|选了|填了|以为是)([一-鿿]{2,10})(?=[，。！？、,；;]|$)'),
              ('judgement',r'我只(?:看|按|根据)[^。！？；]{1,22}?就[^。！？；]{0,12}?(?:标了|画成|标成|认作|判作|当作)([一-鿿]{2,10})(?=[，。！？、,；;]|$)'),
              ('single_factor',r'只要([一-鿿]{2,9}?)(?:一样|相同|不变|相等)[，, ]*就(?:不用|无需|不必)(?:比较|看|检查|管|考虑)'),
              ('single_factor',r'只(?:要|用|看)(?:知道|看|根据)?([一-鿿]{2,10}?)(?:就行|就够|便可|即可)'))
    for text in prompts[-4:]:
        if re.search('例如|比如|假如|如果|假设|引用|有人|同学|他说|她说|[「“"]',text):continue
        for kind,pattern in patterns:
            match=re.search(pattern,text)
            if not match or re.search('不是|没说|没选|不认为|不觉得|不只|并非|名字|地址|姓名|账号|密码',text):continue
            term=match[1]
            from .learning_notes import valid_step
            step=dict(kind=kind,term=term)
            if not valid_step(step,index):continue
            if kind=='judgement':
                reason=re.match(r'[，,。；;]\s*(?:理由是|因为|依据是)([一-鿿]{2,8})(?=[，,。；;！!?？]|$)',text[match.end():])
                if (reason and reason[1]!=term and reason[1] in text[:match.start()]
                        and valid_step(dict(step,reason=reason[1]),index)):
                    step['reason']=reason[1]
                else:
                    feature=re.match(r'我只看(?:图上|表里|图中|表中)?([一-鿿]{1,5}([一-鿿])不\2)[，, ]?就',match[0])
                    if feature and valid_step(dict(step,reason=feature[1]),index):
                        step['reason']=feature[1]
            if step not in labels:labels.append(step)
    if len(labels)==1:
        from .learning_notes import personal_revision
        personal_revision(labels[0],context.get('messages',[]),index)
    return labels[-2:]


def joined_lines(text):
    """Join only a line break within a Chinese word, preserving order and punctuation."""
    return re.sub(r'(?<=[一-鿿])[ \t]*[\r\n]+[ \t]*(?=[一-鿿])','',text)


def search_wording(original, resolved, profiles):
    """Remove catalogue metadata and guessed examples inserted by the resolver.
    The user's original qualifiers and the actual selected scope stay intact.
    """
    if original==resolved or not resolved:return resolved
    value=resolved
    for profile in profiles.values():
        title=profile.get('title','')
        if not isinstance(title,str) or len(title)<4:continue
        short=re.sub(r'[（(][^()（）]{1,28}[)）]$','',title).strip()
        for name in sorted({title,short},key=len,reverse=True):
            if len(name)<4 or name in original:continue
            value=re.sub(r'^(?:在|根据|按照|从)?《?'+re.escape(name)+r'》?(?:书|一书)?(?:当中|中|里|上)\s*[，,：:]?\s*','',value)
    if re.search('叫啥|叫什么|哪种|名称|名字|称为|术语',original):
        value=re.sub(r'[（(](?:比如|例如|如|可能是)[^（）()]{1,25}[)）]',
                     lambda m:m[0] if m[0][1:-1] in original else '',value)
    return value if len(value.strip())>=4 else original


def conceptual_drawing(question,resolved):
    """A learner may describe a diagram to reason about it or ask how to sketch one."""
    if question and direction_convention(question):return True
    if (question and len(question)<=240 and not _UNSAFE.search(question)
            and re.search('复述|挑错|说一遍|我的理解|我理解|这样理解',question)
            and re.search('只要|就能|一定|肯定|必然|不需要|不用|不必',question)
            and not re.search(r'图|表|公式|原页|附件|上传|颜色|位置|箭头|符号|字母|线型|刻度|标记',question)):
        return True
    if (question and len(question)<=240 and not _UNSAFE.search(question)
            and re.search(r'我(?:只|光|单单|仅仅|仅).{0,22}(?:就|便|直接).{0,21}(?:画|标|判断|填)',question)
            and re.search(r'检查|错在哪|问题在哪|对吗|可以吗|合适吗',question)
            and not re.search(r'附件|上传|原图|截图|这[张幅]|那[张幅]|哪[条根]|图例|标记|请看|辨认|识别|颜色|图\s*\d|指出.{0,5}位置',question)):
        return True
    if (question and len(question)<=300 and not _UNSAFE.search(question)
            and re.search(r'第一次|刚开始|入门|零基础|还没学|先.{0,12}还是先',question)
            and re.search(r'先会做什么|先学什么|先学到哪|阅读顺序|先读|连着看|连着读',question)
            and not re.search(r'(?:图|表|式)\s*[（(]?\d|第.{0,4}页|原图|截图|图片|附件|实线|虚线|颜色|'
                              r'[这那该此][张幅个]?图|图中|图里|图上|读出|标记|标注|符号|图例|位置|圈出|画出',question)):
        return True
    if (not question or len(question)>300 or _UNSAFE.search(question)
            or re.search(r'(?:图|表|式)\s*[（(]?\d|(?:这|那|此|该|上|下)(?:一|两)?(?:幅|张|个)?[^，,。；;？！?\n]{0,5}图|原图|附图|'
                         r'图片|附[件录]|截[图屏]|上传|照片|原页|图版|图例|图号|配图|插图|颜色|色块|线型|'
                         r'实线|虚线|哪根|哪条|哪个位置|标记|符号|标注(?!格式)|坐标值|数据点|读出|读取|'
                         r'像素|看图|查图|对着图|对照图|辨认|示意图中|公式|上下标|表格|画在图|图上标',question)):
        return False
    if ('哪个是' in question and '用箭头' not in question):return False
    if re.search(r'原图|图\s*\d|所附|截图|上传|附件|图例|原页|图中读取',resolved):return False
    # Determine whether there is an actual observation left to make.
    # A study plan and a classification of user-supplied readings are
    # different tasks from locating a mark or verifying the reading.
    if not re.search(r'哪(?:一|几)?(?:个|处|点|行|列|格)|哪些数字|方位|位置|坐标|画出|核对读数|图[里中](?!我?(?:读到|量出|量得|已知|测到|测得|给定))|'
                     r'刻度|识别|对照原|看清|看得清|[红黄蓝绿黑白]线',question):
        if re.search(r'学习顺序|先(?:学|读|看).{0,6}(?:到哪|哪一?[章节部分]|哪些[章节])|'
                     r'学到什么程度|学到哪一步|从哪里学起|从哪儿开始学|先学什么|入门顺序|先会做什么|(?:排|安排).{0,6}顺序|先.{1,18}还是先.{1,21}(?:读|看|学)',question):
            return True
        # A rewrite adding a verb such as “draw” is not a request to inspect pixels.
        if (re.search(r'(?:画|绘制|作图|制图).{0,12}时',question)
                and re.search(r'遇到|碰上|如果|假如|若|当.{1,15}时',question)
                and re.search(r'要|需要|应该|能否|可以|是不是|是否|用不用',question)
                and not re.search(r'哪|这里|那里|这处|图上|图示|读数|对着|依据此|参照|书中|书里|课本|教材',question)):
            return True
        supplied=bool(re.search(r'(?:读到|读清|量出|量得|已知|测到|测得|给定).{0,26}[+-]?\d',question))
        if supplied and re.search(r'怎么判|如何判|归类|分类|等级|能否推|能推出|能据此|符合.{0,4}标准',question):
            return True
        if re.search(r'(?:仅凭|只(?:有|给|凭|靠)).{0,22}图.{0,10}(?:就能|能否|可以直接|能直接)',question):
            return True
    if re.search('图中|图里',question):return False
    # A general rule for constructing or comparing diagrams can be
    # evaluated from prose. Requests for concrete marks have priority above.
    if (not re.search(r'哪里|哪儿|哪根|哪条|线段|位置|哪边|哪个是|哪一个|读数|颜色|坐标|表中|图上这个',question)
            and re.search(r'图(?:时|的|里|上|，|中|和|与).{0,16}(?:各管|各指|各代表|依据|出处|原理|一定|必然|各自)|'
                          r'(?:只剩|仅凭|只有|光凭|没有).{0,28}(?:反推|还原|确定|推断).{0,12}(?:怎么画|画法|画出)|'
                          r'(?:画法|绘制方法|作图方法).{0,16}(?:限制|适用|局限|前提)',question)):
        return True
    if (re.search('同一|相同|不变',question) and re.search('分布|配置|排列|布局',question)
            and re.search('放到|挪到|换到|换成|换为|改到',question)
            and re.search('变|改|区别|不同',question) and not re.search('哪个位置|画在|找出',question)):
        return True
    if re.search(r'(?:要是|如果|换成|假如).{1,48}(?:方法|画法|算法).{0,15}(?:照搬|适用|照用|可行|沿用)',question):
        return True
    return bool(re.search(r'(?:为什么|为啥|怎么).{0,24}图上.{0,15}(?:却|总是|一般|大致|通常|往往)|'
                          r'用箭头.{0,6}(?:讲|解释|说明)|图上.{1,48}(?:走向|方向|分布|横轴|纵轴).{1,45}(?:该|应|如何|怎么)画|'
                          r'(?:如果|假如|若|换成).{0,42}(?:同样|不变|换个).{0,48}(?:箭头|方向).{0,8}变|'
                          r'(?:检验|判断).{0,20}(?:画法|方法).{0,36}(?:一定|必然|原理)',question))


def paired_excerpt(focus,selected):
    """A short joint label can stand for two separate labels in the same passage.

    Require a comparison in the original, a second independent subject and
    both exact terms. A matching word in another chapter is not a second side.
    """
    for label in dict.fromkeys(focus):
        if not 4<=len(label)<=7 or label[0]==label[1]:continue
        names=tuple(char+label[2:] for char in label[:2])
        subjects=[t for t in focus if len(t)>=3 and t not in label and label not in t
                  and not any(t in name or name in t for name in names)]
        if not subjects:continue
        for item,c in selected:
            text=c['semantic_text']
            if len(text)>6000 or not all(n in text for n in names) or _UNSAFE.search(text):continue
            rows=[t.strip() for t in re.split(r'(?<=[。！？])|\n+',text) if t.strip()]
            def usable(t):
                return (10<=len(t)<=145 and t.endswith('。') and
                        not re.search(r'[\x00-\x1f\x60\[\]#\\$*_{}<>]',t))
            for j,line in enumerate(rows):
                if not (usable(line) and all(n in line for n in names)
                        and re.search('相反|不同|相同|相等|高于|低于|大于|小于|相比|一致|相似|相差',line)):
                    continue
                for lead in reversed(rows[max(0,j-2):j]):
                    topic=next((t for t in subjects if t in lead),None)
                    if (topic and usable(lead) and sum(n in lead for n in names)==1):
                        return item,[lead,line],[topic,*names]
    return None


def complementary_quotes(ordered):
    """Keep the best match and make room for an applicable exception if present."""
    if len(ordered)<2:return ordered
    first=ordered[0]
    from .source_support import terms
    def limit(s):
        return bool(re.search('影响|例外|不适用|失效|限制|不能|未必|偏离|相反|不再|除非|才可',s))
    if limit(first[2]):return ordered
    shared=terms(first[2])
    alternatives=[]
    for pos,row in enumerate(ordered[1:],1):
        if row[4]['id']==first[4]['id'] or not limit(row[2]):continue
        overlap={x for x in shared&terms(row[2]) if len(x)>=2 and not x.isnumeric()}
        if len(overlap)<2 or not any(len(t)>=3 and t in row[2] for t in row[3]):continue
        alternatives.append((-len(overlap),pos))
    if not alternatives:return ordered
    i=min(alternatives)[1]
    return [first,ordered[i],*ordered[1:i],*ordered[i+1:]]


def defer_formula_preview(question):
    """Offer clickable citations without automatically opening mathematical material."""
    noun=r'(?:数学)?(?:公式|方程(?:式)?|算式|表达式|推导过程)'
    block=(r'(?:不要|不用|先不|暂时不|别|无需|不必|避免|能不|可以不)'
           r'(?:再|先|给我|给咱们|一上来|直接){0,2}'
           r'(?:写出?|列出?|给出|展示|放|附上?|贴出?|出现|上|使用|用|带|讲|引入)?'+noun)
    request=r'(?:再|最后|随后|然后|现在|还是|也要|可以).{0,7}(?:给出|列出?|写出?|附上?|展示|用)'+noun
    match=re.search(block,question)
    return bool(match and not re.search(request,question[match.end():]))


def quoted_conditions(question,context,chunks,profiles):
    """Resolve a request to look up conditions using phrases in the active source.

    A quoted phrase can seed local ranking. It never becomes a citation,
    a user-provided condition, or a piece of conversation sent for review.
    """
    if (not context or context.get('omitted_messages')!=0 or 'focus_pair' in context
            or not re.search('这些|上述|那些|刚才|前面|上面|这个|那几个',question)
            or not re.search('适用|条件|前提|限制|约束|限定|范围|假设',question)
            or not re.search('原话|原文|出处|在哪|哪里|哪一?[页段]|依据',question)
            or not profiles or any(p.get('source_scope')=='temporary_document' for p in profiles.values())):
        return []
    pair=context.get('messages',[])[-2:]
    if [m.get('role') for m in pair]!=['user','assistant']:return []
    previous,answer=(m.get('content','') for m in pair)
    if (not answer or len(answer)>2200 or not re.search(r'\[E\d+\]',answer)
            or any(p.search(q) for p in (_UNSAFE,_DOC,_SWITCH) for q in (question,previous))
            or _UNSAFE.search(answer) or _SWITCH.search(answer)
            or _DOC.search(re.sub(r'(?<!这)一份材料(?=限定|指出|强调|说明|认为)', '',answer))
            or re.search('改成|撤回|换个|换成|不再|重新开始|忘了|重来|作废',question)):return []
    candidates=list(dict.fromkeys(re.findall(r'“([一-鿿]{4,12})”',answer)))
    if not 1<=len(candidates)<=4:return []
    eligible=set()
    for c in chunks:
        if (c.get('book_ref') not in profiles or c.get('source_scope')=='temporary_document'
                or c.get('content_type')!='text' or c.get('source_kind','pdf')!='pdf'):continue
        for k in candidates:
            if k in c.get('text',''):eligible.add(k)
        if len(eligible)==len(candidates):break
    return [k for k in candidates if k in eligible]


def scoped_method_terms(question,context,chunks):
    """Reuse only the prior student's confirmed subject in a narrowed search."""
    if (not context or context.get('omitted_messages') or 'focus_pair' in context
            or _SWITCH.search(question) or _UNSAFE.search(question)
            or not re.search(r'这(?:一)?(?:本|份)|当前(?:书|资料)|只看|只翻',question)
            or not re.search(r'地方|出处|位置|哪[页里儿]|依据|方法|做法|画法|步骤|原文',question)):
        return []
    previous=next((m['content'] for m in reversed(context.get('messages',[])) if m.get('role')=='user'),None)
    if (not previous or _SWITCH.search(previous) or _UNSAFE.search(previous)
            or not re.search('笔记|复习|学过|记录|上次|前面',previous)):return []
    valid=[s for s in topic_terms([previous],chunks) if len(s)>=3 and s in previous
           and not re.search('笔记|记录|上次|复习|学过|记住|找到|想起',s)]
    return valid[:3]


def method_query(question,resolved,terms):
    """Normalize a scoped lookup independently of the local paraphrase."""
    if (not terms or _SWITCH.search(question) or _UNSAFE.search(question)
            or any(t in question for t in terms)
            or not re.search('地方|出处|讲|哪里|哪儿|哪页|依据|方法|画法|做法|原文',question)
            or re.search('另|换|跳到|不再|改问|改看|而是|除了|不涉及|的新',question)):
        return resolved
    combined=' '.join(terms)+' '+question
    return combined if len(combined)<=1000 else resolved


def source_card(context,index,result,*,selected_terms=(),section=(),question=''):
    """Extract review locations from the active textbook only. Never copy a chat into a card."""
    messages=(context or {}).get('messages',[])
    prompts=[m['content'] for m in messages if m['role']=='user']
    if (not prompts or result.get('status') not in ('answered','partial')
            or any(_SWITCH.search(q) or _UNSAFE.search(q) for q in prompts)):
        return None
    selected=[]
    for item in result.get('sources',[]):
        chunk=index.chunks.get(item.get('chunk_id'))
        if (not chunk or item.get('source_scope')=='temporary_document'
                or chunk.get('source_scope')=='temporary_document'
                or item.get('source_kind','pdf')!='pdf' or chunk.get('source_kind','pdf')!='pdf'
                or not re.fullmatch('E[0-9]+',item.get('id',''))
                or not all(item.get(k) and item[k]==chunk.get(k) for k in ('book_id','version','source_sha256','book_ref'))
                or item.get('pdf_pages')!=[chunk['pdf_page_start'],chunk['pdf_page_end']]):
            return None
        selected.append((item,chunk))
    if not selected:
        return None
    if question and not _UNSAFE.search(question):
        from .lesson_map import contrast_notes
        comparison=contrast_notes(question,prompts,selected)
        if comparison:
            title='复习　'+'、'.join(comparison['labels'])
            body='教材摘录，依次核对两个对象的区别、适用条件、容易忽略的步骤。'
            refs=[]
            for source,line in comparison['entries']:
                body+='\n\n“'+line+'” ['+source['id']+']'
                refs.append(source)
            return title,dict(answer=body,status='partial',trace_id=result['trace_id'],sources=refs)
    terms=[t for t in review_terms(prompts,[c for _,c in selected])
           if t not in {'判断','比较','可以','分别','理解','说明','条件','依据'}][:3]
    # The whole index can establish a repeated term that appears only once
    # in a short excerpt. Recheck both the learner wording and the chosen quote.
    focus=[t for t in selected_terms if re.fullmatch('[一-鿿]{3,7}',t)
           and any(t in q for q in prompts) and not _UNSAFE.search(t)]
    terms=list(dict.fromkeys(focus+terms))[:5]
    # A paired label can be written in full in the question but split across
    # clauses in the source. Give a repeated, concrete subterm its own vote.
    for term in focus:
        if len(term)<4:continue
        for i in range(len(term)-2):
            short=term[i:i+3]
            if (short in terms or not any(short in c.get('semantic_text','') for _,c in selected)):continue
            if any(sum(part in q for q in prompts)>=2 for part in (short[:2],short[-2:])):
                terms.append(short)
    if not terms:
        return None
    from .learning import _contrasts
    possible=[];linked=[];pairs=[]
    for rank,(item,c) in enumerate(selected):
        for pair,lo in _contrasts(c['semantic_text']):
            line=joined_lines(pair[0])
            hits=[t for t in terms if t in line]
            if (any(len(t)>=3 for t in hits) and 10<=len(line)<=145 and not _UNSAFE.search(line)
                    and not re.search(r'[\x00-\x1f\x60\[\]#\\$*_{}]',line)):
                pairs.append((-len(hits),rank,line,hits,item))
    for i,(item,c) in enumerate(selected):
        for line in re.split(r'(?<=[。！？])|\n',c['semantic_text']):
            line=line.strip()
            # Keep the exact sentence after a symbolic field code. Only the
            # leading label is omitted. Never convert formula bodies into facts.
            label=re.match(r'^\$[A-Za-z0-9_{} ]{1,35}\$\s*—{1,3}\s*',line)
            if label:line=line[label.end():]
            hits=[term for term in terms if term in line]
            if (not 10<=len(line)<=145 or not line.endswith(('。','！','？'))
                    or _UNSAFE.search(line) or re.search(r'[\x00-\x1f\x60\[\]#\\$*_{}]',line)):
                continue
            if hits:
                # A joint label in the question is not enough to turn one
                # side of an unrelated comparison into a matching topic.
                if (any(len(t)>=4 and t[0]!=t[1] and all(ch+t[2:] in line for ch in t[:2])
                        and all(h in t or h[1:]==t[2:] for h in hits) for t in focus)
                        and not any(t in c['semantic_text'] for t in focus)):
                    continue
                possible.append((-len(hits),i,line,hits,item))
            else:
                name=cited_label_excerpt(line,result.get('answer','').split('来源（')[0],item['id'])
                if name:linked.append((0,i,line,[name],item))
    fields=comparison_fields(prompts[-1],[dict(item,text=c['semantic_text']) for item,c in selected],section)
    if fields:
        by_id={item['chunk_id']:item for item,c in selected}
        possible=[(-1,i,f['quote'],[f['name']],by_id[f['chunk_id']]) for i,f in enumerate(fields)]
    elif pairs:
        possible=pairs
    else:
        if not possible:return None
        possible.extend(linked)
    refs=[];excerpt=[];labels=[]
    joint=paired_excerpt(focus,selected) if not fields and not pairs else None
    # Two weak incidental words must not outrank a precise subject.
    specific=not fields and any(any(len(t)>=3 for t in row[3]) for row in possible if row not in linked)
    if specific:
        possible=[row for row in possible if any(len(t)>=3 for t in row[3]) or row in linked]
    from .learning_notes import topic_parts
    counts=Counter()
    for q in dict.fromkeys(prompts[-4:]):
        counts.update({term for _,term in topic_parts(q)})
    repeated={term for term,count in counts.items() if count>=2}
    def rank_quote(row):
        # Repeated learner vocabulary outweighs a coincidental second word.
        # Keep a deliberately paired definition and a contrast intact.
        repeated_match=not fields and any(t in row[2] for t in repeated)
        longest=max((len(t) for t in row[3]),default=0)
        salient=sum(len(t)>=3 for t in row[3])
        return (not repeated_match,-salient,-longest)+row[:2] if not fields else (False,0,0)+row[:2]
    ordered=sorted(possible,key=rank_quote)
    if not fields and not pairs and not joint:
        ordered=complementary_quotes(ordered)
    for _,_,line,hits,item in ordered:
        if item in refs or line in excerpt:
            continue
        refs.append(item)
        excerpt.append(line)
        labels.extend(hits)
        if len(refs)==2:
            break
    if joint:
        item,excerpt,labels=joint
        refs=[item]
        # If the second sentence names both alternatives on its own, use
        # the other slot for a requested definition, not a second mention
        # of just one alternative. Bind both passages to the active edition.
        topic=labels[0]
        gaps={part for key in focus if key not in labels and len(key)>=3
              for part in (key,key[-3:]) if part not in topic and part not in ' '.join(excerpt)}
        if gaps and not re.match('但|它|其|该|因此|由此|上述|此时',excerpt[1]):
            choices=[]
            for ref,c in selected:
                if ref['book_ref']!=item['book_ref'] or ref['id']==item['id']:continue
                for raw in re.split(r'(?<=[。！？])|\n',c['semantic_text']):
                    line=raw.strip()
                    if (not 10<=len(line)<=145 or not line.endswith('。') or _UNSAFE.search(line)
                            or re.search(r'[\x00-\x1f\x60\[\]#\\$*_{}<>]',line)
                            or not re.match(re.escape(topic)+r'(?:是|指|定义为)',line)):continue
                    hits=[k for k in gaps if k in line]
                    if hits:choices.append((max(map(len,hits)),line,ref))
            if choices:
                _,excerpt[0],other=max(choices,key=lambda v:v[0])
                refs=[other,item]
                joint=None
    if not refs:
        return None
    title='复习　'+'、'.join(list(dict.fromkeys(labels))[:3])
    body='教材摘录，待对照原页。这一栏只列教材原句，不包含个人回答或纠错结论。\n\n'
    if fields:
        body=body.rstrip()+'第二条是同节的候选条目，请对照原页确认它是否对应你说的那一栏。\n\n'
    body+='\n\n'.join('“'+line+'” ['+ref['id']+']' for line,ref in zip(excerpt,refs*2 if joint else refs,strict=True))
    return title,dict(answer=body,status='partial',trace_id=result['trace_id'],sources=refs)


def missing_comparison_context(question,context):
    """A reference to a missing conversation cannot identify a document comparison."""
    context=context or {}
    return bool(not context.get('messages') and context.get('omitted_messages')
                and re.search(r'(?:刚才|之前|前面|上[一回轮次]).{0,8}(?:说|提到|讲|解释|答|提过|列出)',question))


def exercise_chunks(rows,registered,profiles,hints,count):
    """Join original search passages to registered image blocks on the exact source page."""
    indexed={(r.get('book_ref'),r.get('pdf_page_start')) for r in registered
             if r.get('image_paths') and r.get('pdf_page_start')==r.get('pdf_page_end')}
    candidates=[]
    by_page={}
    for row in rows:
        key=row.get('book_ref'),row.get('pdf_page_start')
        if key not in indexed or not key[1] or key[1]!=row.get('pdf_page_end'):
            continue
        text=row.get('semantic_text','')
        if not text or (hints and not any(h in text for h in hints[:2])):
            continue
        if key not in by_page:
            by_page[key]=row
            candidates.append(dict(book_ref=key[0],pdf_pages=[key[1],key[1]],
                                   text=text,has_image_block=True))
    return [by_page[k] for k in exercise_pages(candidates,profiles,hints,count)]


def exercise_pages(bundle, profiles, hints, count):
    """Choose distinct illustrated original pages from the active retrieval only."""
    ranked=[]
    for rank,item in enumerate(bundle):
        ref=item.get('book_ref')
        profile=profiles.get(ref)
        pages=item.get('pdf_pages')
        if (not profile or profile.get('source_scope')=='temporary_document'
                or profile.get('locator_kind') in ('rendered_pdf_candidates','rendered_pdf_page')
                or not pages or pages[0]!=pages[-1]):
            continue
        text=item.get('text','')
        if not item.get('has_image_block') and not item.get('image_paths') and not re.search(r'(?m)^\s*(?:图|Fig[.]?)\s*\d+[-.－\d]*\s*\S+',text):
            continue
        score=sum(len(t) for t in set(hints) if len(t)>1 and t in text)
        ranked.append((-score,rank,(ref,pages[0])))
    keys=list(dict.fromkeys(key for _,_,key in sorted(ranked)))
    return keys[:count] if 1<=count<=3 and len(keys)>=count else []


_LISTED_PAGE = re.compile(r'(?m)^[^\r\n]{1,120}?(?:…{2,}|[.．·]{3,})[ \t]*[（(]?\d{1,5}[）)]?[ \t]*\r?$')
_FIGURE_LEAD = re.compile(r'(?:如|见|参阅|参看|详见)\s*(?:图|表)\s*\d|(?:图|表)\s*\d+(?:[.．-]\d+)*\s*所示')


def promote_visual_target(retrieval,profiles,chunks,question):
    """Prefer a named caption or matching equation on a single eligible original page."""
    if (not profiles or not question or _UNSAFE.search(question)
            or re.search(r'(?:图|表|公式|式)\s*[（(]?\d|第.{1,6}页|附件|截图|上传|清单|目录',question)):return
    formula=bool(re.search('分母|分子|上下标|下标|上标|原式|偏导|积分限',question))
    if not formula and not re.search('图|箭头|插画|示意|配图',question):return
    chosen=retrieval.get('selected_ids',[])
    ranked=[]
    for rank,key in enumerate(retrieval.get('original_order',[])[:64]):
        c=chunks.get(key) or {}
        ref=c.get('book_ref')
        if (ref not in profiles or profiles[ref].get('source_scope')=='temporary_document'
                or c.get('source_scope')=='temporary_document' or c.get('source_kind','pdf')!='pdf'
                or not c.get('pdf_page_start') or not c.get('pdf_page_end')
                or c.get('pdf_page_end')-c.get('pdf_page_start') not in ((0,1) if formula else (0,))):continue
        text=c.get('semantic_text','')
        if not text or len(text)>2100:continue
        if formula:
            if not re.search(r'\\(?:d?frac|partial|int|sum)\b',text):continue
            if re.search('分母|分子',question) and not re.search(r'\\d?frac\b',text):continue
            from .learning_notes import topic_parts
            matches={t for _,t in topic_parts(question) if t in text and
                     not re.search('原式|公式|分母|分子|偏导|上下标|下标|上标|式子|哪个|小字|沿着|方向|边读',t)}
            if not matches:continue
            intro=re.search(r'(?:表达式|可写|写成|展开|公式|分解|等式|定义式).{0,14}[：:]',text[:120])
            if c['pdf_page_start']!=c['pdf_page_end'] and not intro:continue
            score=max(map(len,matches))+min(3,len(matches))+3*bool(intro)
            if any(t in text[:100] for t in matches):score+=1
        else:
            captions=re.findall(r'(?m)^[ \t]*图[ \t]*[0-9]+(?:[.．-][0-9]+)*[ \t]+([一-鿿]{3,16})[ \t]*$',text)
            matched=[s for s in captions if s in question and not _UNSAFE.search(s)]
            if not matched:continue
            score=max(map(len,matched))
        ranked.append((-score,rank,key,ref,c['pdf_page_start']))
    if not ranked:return
    top=min(ranked)
    if not formula and len({(ref,page) for value,_,_,ref,page in ranked if value==top[0]})!=1:return
    key=top[2]
    if key not in chosen and len(chosen)>=10:return
    retrieval['visual_target']=dict(chunk_id=key,reason='equation' if formula else 'caption')
    retrieval['selected_ids']=[key]+[k for k in chosen if k!=key]


def focus_layout(retrieval,profiles,chunks,question,hints):
    """Rank whole illustrated pages for placement and legend questions.

    Keep an existing exact match. Require the same registered edition, an
    illustration and an independently retrieved passage sharing that page.
    """
    if (not profiles or retrieval.get('visual_target') or not 1<=len(question)<=300
            or _UNSAFE.search(question) or re.search(r'图\s*[（(]?\d|第.{1,5}页|目录|公式|原式|上传|截图|附件|这张|图表清单',question)
            or not re.search(r'位置|哪[里儿边]|在哪|周围|旁边|填图|格式|图例|笔画|标记|符号|写在|哪个|模式图',question)):
        return
    from collections import defaultdict
    query=re.sub(r'一个|图上|那里|在哪|既然|旁边|哪儿|哪里|刚开始|整张|都是|什么|怎么|哪个|表示|哪里|在哪|哪个位置|周围|数字|那条|刚才|看懂|我想|上面|这个|一下|填在|写在|模式|能否|分别|资料|教材|看看',' ',question)
    words={s[i:i+2] for s in re.findall('[一-鿿]{2,}',query) for i in range(len(s)-1)}
    words.update(t for t in hints if len(t)>=3 and t in question)
    numbers=set(re.findall(r'(?<!\d)\d{2,5}(?!\d)',query))
    if not words:return
    def page_key(c):
        ref=c.get('book_ref');p=c.get('pdf_page_start')
        if (ref in profiles and profiles[ref].get('source_scope')!='temporary_document'
                and profiles[ref].get('locator_kind') not in ('rendered_pdf_candidates','rendered_pdf_page')
                and c.get('source_scope')!='temporary_document' and c.get('source_kind','pdf')=='pdf'
                and p and c.get('pdf_page_end') in (p,p+1)):
            return ref,p
    figures={page_key(c) for c in chunks.values() if c.get('image_paths') and c.get('content_type')=='image'
             and c.get('pdf_page_start')==c.get('pdf_page_end')}
    figures.discard(None)
    if not figures:return
    by_page=defaultdict(list)
    for rank,cid in enumerate(retrieval.get('original_order',())[:120]):
        c=chunks.get(cid,{})
        page=page_key(c)
        if page not in figures:continue
        body=c.get('semantic_text','')
        if not body or len(body)>2600 or len(_LISTED_PAGE.findall(body))>=2:continue
        # The text stays in the untrusted source bundle. Never put it into instructions.
        text=' '.join(c.get('heading_path',[])[1:])+' '+body
        hits={t for t in words if t in text}
        numeric=numbers.intersection(re.findall(r'(?<!\d)\d{2,5}(?!\d)',body))
        layout_marker=bool(re.search(r'(?:格式|填写|位置|排列|标注|样式|标记|图例|符号|布局|标牌).{0,18}(?:图\s*\d|如下|所示)',body))
        by_page[page].append((hits,numeric,rank,cid,bool(_FIGURE_LEAD.search(body)),layout_marker))
    scored=[]
    for page,lines in by_page.items():
        hits=set().union(*(l[0] for l in lines))
        values=set().union(*(l[1] for l in lines))
        if len(hits)<2 or numbers and not values:continue
        if not any(l[4] for l in lines) and not values and len(hits)<3:continue
        headings=' '.join(' '.join(chunks[l[3]].get('heading_path',[])[1:]) for l in lines)
        labeled=sum(t in headings for t in hits)
        weight=2*len(hits)+3*labeled+4*len(values)+3*any(l[4] for l in lines)+7*any(l[5] for l in lines)
        best=min(lines,key=lambda r:(-len(r[1]),-len(r[0]),not r[5],r[2]))
        scored.append((-weight,best[2],best[3]))
    scored.sort()
    if not scored or (len(scored)>1 and scored[0][0]==scored[1][0]):return
    key=scored[0][2]
    old=retrieval['selected_ids']
    if key not in old and len(old)>=10:return
    retrieval['selected_ids']=[key]+[v for v in old if v!=key]
    retrieval['visual_target']=dict(chunk_id=key,reason='illustrated_layout')


def promote_marked_label(retrieval,profiles,chunks,question):
    from .source_review import marked_label_ranges
    eligible={key for key,p in profiles.items() if p.get('source_scope')!='temporary_document'
              and p.get('locator_kind') not in ('rendered_pdf_candidates','rendered_pdf_page')}
    matches=marked_label_ranges(question,(c for c in chunks.values() if c.get('book_ref') in eligible))
    if not matches:return
    ids=retrieval['selected_ids']
    # Give each source a turn before retaining additional examples. Never
    # remove the other selected book's only evidence to add a label.
    primary={}
    for key in matches:primary.setdefault(chunks[key]['book_ref'],key)
    added=list(dict.fromkeys([*primary.values(),*matches]))
    new=[k for k in added if k not in ids][:max(0,10-len(ids))]
    head=[k for k in added if k in ids or k in new]
    retrieval['selected_ids']=list(dict.fromkeys([*head,*ids]))
    retrieval['marked_label_ids']=head


def panel_series(retrieval,profiles,chunks,question):
    """Reconnect a uniquely matched sequence anchored in the authorized ranking."""
    if (retrieval.get('visual_target') or not re.search(r'图|一张比一张',question)
            or not re.search('过程|阶段|组图|演变|一张比一张|连续|先后',question)
            or re.search(r'图\s*\d',question) or _UNSAFE.search(question)):return
    from .source_support import terms
    query=terms(question)-set('这个 那个 图上 看图 对比 变化 过程 阶段 组图 一张 演变 连续 怎么 什么 为什么 图中 图里 哪些'.split())
    series={}
    def collect(rank,key,adjacent=False):
        c=chunks.get(key,{})
        ref=c.get('book_ref')
        page=c.get('pdf_page_start')
        text=c.get('text') or ''
        if (ref not in profiles or profiles[ref].get('source_scope')=='temporary_document'
                or profiles[ref].get('locator_kind') in ('rendered_pdf_candidates','rendered_pdf_page')
                or c.get('content_type')!='text' or c.get('source_kind','pdf')!='pdf'
                or c.get('source_scope')=='temporary_document' or not c.get('version')
                or not c.get('source_sha256') or not isinstance(page,int) or c.get('pdf_page_end') not in (page,page+1)
                or len(text)>600 or _UNSAFE.search(text)):return
        parts=re.findall(r'图\s*(\d+(?:[.．-]\d+)+)\s*[（(]([a-zA-Z甲乙丙丁])[）)]',text)
        if len({n for n,_ in parts})!=1:return
        n,part=parts[0]
        anchor=any(len(x)>=2 and x in text for x in query)
        identity=(ref,c['version'],c['source_sha256'],n)
        if adjacent and identity not in allowed:return
        series.setdefault(identity,[]).append((page,part.lower(),key,anchor,rank))
    ranked=list(dict.fromkeys(retrieval.get('original_order',())[:32]))
    for rank,key in enumerate(ranked):collect(rank,key)
    # A paragraph spanning a page break gives a bounded continuation. Do
    # not search another edition or treat nearby paragraphs as evidence.
    def anchored(rows):
        # Strong structural corroboration can substitute for one high rank.
        # Isolated or widely scattered hits never qualify.
        ranked_rows=[x for x in rows if x[4]<32]
        if not ranked_rows:return False
        # Consecutive, numbered subsection headings plus regularly ordered
        # panel letters survive ranking jitter between neighbouring chapters.
        if len(ranked_rows)>=3 and any(x[3] for x in ranked_rows):
            ordered=sorted(ranked_rows,key=lambda x:x[1])
            letters=[ord(x[1]) for x in ordered]
            gaps={b-a for a,b in zip(letters,letters[1:])}
            nums=[]
            for _,_,key,_,_ in ordered:
                title=(chunks[key].get('heading_path') or [''])[-1]
                m=re.match(r'^\s*[(（]([一二三四五六七八九1-9])[）)]',title)
                if not m:break
                nums.append(int(m[1]) if m[1].isdigit() else '〇一二三四五六七八九'.index(m[1]))
            if (len(nums)==len(ordered) and gaps in ({1},{2})
                    and all(b==a+1 for a,b in zip(nums,nums[1:]))
                    and max(x[0] for x in ordered)-min(x[0] for x in ordered)<=1):return True
        return (min(x[4] for x in ranked_rows)<12 or
                (len(ranked_rows)>=3 and max(x[4] for x in ranked_rows)-min(x[4] for x in ranked_rows)<=4
                 and any(x[3] for x in ranked_rows)))
    allowed={identity for identity,rows in series.items() if len(rows)>=2 and any(x[3] for x in rows)
             and anchored(rows) and len(set(x[1] for x in rows))>=2}
    pages={(identity[0],sheet) for identity in allowed for page,_,k,_,_ in series[identity]
           if chunks[k]['pdf_page_end']==page+1 for sheet in (page,page+1)}
    if pages:
        for key,c in chunks.items():
            if (c.get('book_ref'),c.get('pdf_page_start')) in pages and key not in ranked:
                collect(32,key,True)
    options=[sorted(rows) for rows in series.values() if 3<=len(rows)<=5 and any(x[3] for x in rows)
             and len(set(x[1] for x in rows))==len(rows) and anchored(rows)
             and max(x[0] for x in rows)-min(x[0] for x in rows)<=1]
    if len(options)>1:
        # Resolve ambiguity only by strict inclusion of literal query terms.
        # Ties and distinct topics retain the unmodified retrieval.
        covered=[{x for x in query if len(x)>=2 and any(x in chunks[k]['text']
                  for _,_,k,_,_ in seq)} for seq in options]
        options=[seq for i,seq in enumerate(options) if all(covered[i]>other
                 for j,other in enumerate(covered) if j!=i)]
    if len(options)!=1:return
    ids=[x[2] for x in options[0]]
    ordered=list(dict.fromkeys(ids+list(retrieval.get('selected_ids',()))))
    if len(ordered)>10:
        displaced=ordered[10:]
        if (len(profiles)!=1 or len(ids)>5 or any(
                key in retrieval.get('selected_ids',[])[:5]
                or chunks.get(key,{}).get('content_type')!='text'
                or chunks.get(key,{}).get('book_ref') not in profiles for key in displaced)):return
        retrieval['panel_displaced_candidates']=displaced
        ordered=ordered[:10]
    retrieval['panel_series_ids']=ids
    retrieval['selected_ids']=ordered


def continued_layout(retrieval,profiles,chunks):
    """Consider a captionless figure across a page break, never as textual proof."""
    target=retrieval.get('visual_target') or {}
    if target.get('reason')!='illustrated_layout':return
    anchor=chunks.get(target.get('chunk_id'),{})
    page=anchor.get('pdf_page_start')
    ref=anchor.get('book_ref')
    if (not page or page!=anchor.get('pdf_page_end') or ref not in profiles
            or profiles[ref].get('source_scope')=='temporary_document'
            or profiles[ref].get('locator_kind') in ('rendered_pdf_candidates','rendered_pdf_page')
            or len(retrieval['selected_ids'])>=10):return
    def top(row):
        boxes=[b.get('bbox') for b in row.get('source_blocks',())]
        return min((b[1] for b in boxes if b and len(b)==4 and
                    isinstance(b[1],(int,float)) and 0<=b[1]<=1),default=None)
    def numbers(c):
        return set(re.findall(r'图\s*(\d+(?:[.．－-]\d+)*)',c.get('semantic_text','')))
    y=top(anchor)
    labels=numbers(anchor)
    if y is None or y<.35 or not labels:return
    local=[c for c in chunks.values() if c.get('book_ref')==ref
           and c.get('pdf_page_start')==c.get('pdf_page_end') and c.get('pdf_page_start') in (page,page+1)
           and c.get('source_kind','pdf')=='pdf' and c.get('source_scope')!='temporary_document']
    earlier=[c for c in local if c['pdf_page_start']==page]
    pictures=[c for c in earlier if c.get('content_type')=='image']
    if not pictures or any(top(c) is None or top(c)>=y or
           c.get('heading_block_ids')==anchor.get('heading_block_ids') for c in pictures):return
    # Require a second pointing phrase about that same illustration, with
    # continuous section identity at the break. Do not guess between figures.
    leads=[c for c in earlier if top(c) is not None and top(c)>y and labels & numbers(c)
           and re.search(r'(?:如|见)图\s*\d',c.get('semantic_text',''))]
    if not leads:return
    last=max((c for c in earlier if top(c) is not None),key=top)
    heading=last.get('heading_block_ids')
    if not heading or len(heading)<2:return
    options=[c for c in local if c['pdf_page_start']==page+1 and c.get('content_type')=='image'
             and top(c) is not None and top(c)<.25]
    if len(options)!=1:return
    picture=options[0]
    if (picture.get('heading_block_ids')!=heading or not picture.get('image_paths')
            or picture.get('figure_ids') or picture.get('captions') or picture.get('semantic_text')):return
    key=picture['chunk_id']
    if key not in chunks:return
    retrieval['selected_ids']=list(dict.fromkeys([anchor['chunk_id'],key,*retrieval['selected_ids']]))
    retrieval['visual_target']=dict(chunk_id=key,reason='continued_layout_candidate',
                                    text_chunk_id=anchor['chunk_id'])


def shared_diagram_label(question,previous,chunks,profiles):
    """Recover one diagram name from the learner, verified in the active index."""
    if (not previous or len(previous)>300 or _UNSAFE.search(question+previous)
            or _SWITCH.search(question) or re.search(r'(?:另一[幅张个]|换张|换图)|(?:图|表)\s*\d',question)):
        return None
    pattern=r'(?<![a-zA-Z])([A-Za-zΑ-ω][A-Za-zΑ-ω0-9]{0,7}(?:\s*[-–—]\s*[A-Za-zΑ-ω0-9]{1,8}){0,2}\s*[图表谱])'
    if re.search(pattern,question):return None
    def norm(s):return re.sub(r'[\s$]','',s).replace('–','-').replace('—','-')
    labels={norm(a) for a in re.findall(pattern,previous)}
    if len(labels)!=1:return
    label=next(iter(labels))
    if len(label)<3:return
    if any(c.get('book_ref') in profiles and profiles[c['book_ref']].get('source_scope')!='temporary_document'
           and c.get('source_kind','pdf')=='pdf' and c.get('source_scope')!='temporary_document'
           and label in norm(c.get('semantic_text','')) for c in chunks):
        return label


def lost_visual_operand(question,resolved):
    """A rewrite must keep the learner's variable, labelled object and operation."""
    if not resolved or question==resolved or _UNSAFE.search(question):return False
    if _formula_letters(question)-_formula_letters(resolved):return True
    for noun in re.findall(r'(?:写着|标着|标有|写有|标为)\s*[\d.]+\s*(?:的)?([线点柱格行列])',question):
        if noun not in resolved:return True
    for op,kept in [('相减|减去|求差','减|差'),('相加|加上|求和','加|和|总计'),
                    ('相除|除以','除|比值|商'),('相乘|乘以','乘|乘积')]:
        if re.search(op,question) and not re.search(kept,resolved):return True
    return False


def stale_visual_rewrite(question,resolved,previous):
    """Reject near-repetitions of an old task that dropped new learner terms."""
    if not resolved or not previous or resolved==question or _UNSAFE.search(question):
        return False
    filler=r'怎么|什么|应该|哪个|哪个位置|哪条|可以|老师|在图|图上|一下|你能|能否|如何|那个|这里|就是|请问|能不能|讲讲|带我'
    def pairs(s):
        return {v[i:i+2] for v in re.findall('[一-鿿]{2,}',re.sub(filler,' ',s)) for i in range(len(v)-1)}
    old=pairs(previous)
    new=pairs(question)-old
    if len(new)<5 or len(old)<4:return False
    restored=pairs(resolved)
    copied=len(old & restored)
    retained=len(new & restored)
    # With no trace of the new task, check whether the rewrite was instead
    # dominated by the earlier learner question.
    if not retained and copied>=4 and copied>=len(restored)*.45:return True
    return copied>=max(4,len(old)*.5) and retained<len(new)*.18


def link_diagram(retrieval,profiles,chunks,question,resolved):
    """Connect a procedure to a registered illustrated page, keeping the text separate.

    A neighboring reference is a candidate only when the same figure number is
    repeated on one illustrated page of the same edition. This never establishes
    a visual claim. The reader still needs to see the page.
    """
    if ((retrieval.get('visual_target') or {}).get('reason') not in (None,'illustrated_layout')
            or not 1<=len(question)<=300 or _UNSAFE.search(question)
            or re.search(r'图\s*[（(]?\d|第.{1,5}页|目录|附件|上传|截图|公式|图表清单',question)
            or not re.search('原图|作图|怎么画|画法|怎么.{0,10}定|步骤|起点|交点|沿着|怎么走|演示|对着图',question)):
        return
    def phrases(s):
        return {w[i:i+n] for w in re.findall('[一-鿿]{3,}',s[:350]) for n in range(3,min(9,len(w))+1)
                for i in range(len(w)-n+1)}
    direct=phrases(question)
    hinted=phrases(resolved or '')-direct
    def refs(s):
        return {m.replace('．','.').replace('－','-') for m in re.findall(
            r'图\s*(\d+(?:[.．－-]\d+)*)(?![\d.．－-])',s)}
    def eligible(c):
        ref=c.get('book_ref')
        return (ref in profiles and profiles[ref].get('source_scope')!='temporary_document'
                and profiles[ref].get('locator_kind') not in ('rendered_pdf_candidates','rendered_pdf_page')
                and c.get('source_scope')!='temporary_document' and c.get('source_kind','pdf')=='pdf'
                and c.get('pdf_page_start') and c['pdf_page_start']==c.get('pdf_page_end'))
    ids=retrieval['selected_ids']
    candidates=[]
    for pos,cid in enumerate(ids):
        c=chunks[cid]
        text=c.get('semantic_text','')
        if not eligible(c) or not text or len(text)>2000 or len(_LISTED_PAGE.findall(text))>=2:continue
        labels=refs(text)
        if len(labels)!=1 or not re.search(r'求法|画法|作图|步骤|首先|第一步|先.{1,25}再|作法|方法[：:]|交于',text):
            continue
        intro=phrases(text[:85])
        exact=max(map(len,direct&intro),default=0)
        context=max(map(len,hinted&intro),default=0)
        if exact<3:
            parts={question[i:i+2] for i in range(len(question)-1) if question[i:i+2] in text}
            if context<4 or len(parts)<2:continue
        candidates.append((exact*2+context,pos,cid,labels))
    candidates.sort(reverse=True)
    if not candidates or len(candidates)>1 and candidates[0][0]==candidates[1][0]:return
    _,_,anchor,labels=candidates[0]
    src=chunks[anchor];p=src['pdf_page_start']
    local=[c for c in chunks.values() if c.get('book_ref')==src['book_ref'] and eligible(c)
           and abs(c['pdf_page_start']-p)<=1]
    illustrated={c['pdf_page_start'] for c in local if c.get('content_type')=='image' and c.get('image_paths')}
    nearby={}
    for c in local:
        page=c['pdf_page_start']
        if page not in illustrated:continue
        body=c.get('semantic_text','')
        if (body and len(body)<=2000 and len(_LISTED_PAGE.findall(body))<2
                and labels & refs(body) and c['chunk_id'] in chunks):
            nearby.setdefault(page,c['chunk_id'])
    if len(nearby)!=1:return
    target=anchor if p in nearby else next(iter(nearby.values()))
    if target not in ids and len(ids)>=10:return
    retrieval['selected_ids']=list(dict.fromkeys([anchor,target,*ids]))
    retrieval['visual_target']=dict(chunk_id=target,reason='procedure_figure',text_chunk_id=anchor)


def _letter_definitions(text):
    """Independent LHS letters only. An indexed variable is a different quantity."""
    from .native_math_guard import GREEK
    found=re.findall(r'(?<![a-zA-Z\\])(\\[A-Za-z]+|[A-Za-zα-ωΑ-Ω])\s*=\s*(?!=)',text)
    return {GREEK.get(s[1:]) if s.startswith('\\') else s for s in found}-{None}


def recover_compared_fields(retrieval,profiles,chunks,question,context):
    """Reopen a verified pair of field definitions after one condition changes."""
    if (not context or context.get('omitted_messages')!=0 or 'focus_pair' in context
            or len(profiles)!=1 or not retrieval.get('selected_ids')
            or not re.search('时间|小时|分钟|相隔|间隔|距离|隔了|改成|换成|其实|刚发现',question)
            or not re.search('能比|拿来比|直接比|怎么比|能否比较|能相减|对照|可比',question)
            or _UNSAFE.search(question) or _SWITCH.search(question) or _DOC.search(question)
            or re.search('新题|换道|重来|另一|其他|改看|忘掉|作废',question)):return
    book=next(iter(profiles))
    if profiles[book].get('source_scope')=='temporary_document':return
    msgs=context.get('messages',[])
    if [m.get('role')for m in msgs[-2:]]!=['user','assistant']:return
    prev,reply=[m['content'] for m in msgs[-2:]]
    if _UNSAFE.search(prev) or _SWITCH.search(prev) or _DOC.search(prev) or len(reply)>2300:return
    keys=set(re.findall(r'\\\(([A-Z]{2,7})\\\)',reply))
    quotes=re.findall(r'“([^“”\n]{7,72})”',reply)
    if len(keys)!=2 or not quotes or not re.search(r'\[E\d+\]',reply):return
    matches=[]
    for cid,c in chunks.items():
        if (c.get('book_ref')!=book or c.get('source_scope')=='temporary_document'
                or c.get('source_kind','pdf')!='pdf' or c.get('content_type')!='text'
                or not c.get('version') or not c.get('pdf_page_start')
                or c['pdf_page_start']!=c.get('pdf_page_end')):continue
        text=c.get('text','')
        if not all(key in text for key in keys):continue
        locs=[m for m in re.finditer(r'(?m)^([A-Z]{2,7})\s*—{1,3}[^\n]{5,360}$',text) if m[1] in keys]
        if len(locs)!=2 or {m[1] for m in locs}!=keys:continue
        clean=lambda s:re.sub(r'\s+','',s.replace('，',','))
        if (not any(clean(q) in clean(m[0]) for q in quotes for m in locs)
                or any(_UNSAFE.search(m[0]) for m in locs)):continue
        matches.append((cid,[m.span() for m in locs]))
    if len(matches)!=1:return
    key,lines=matches[0]
    selected=retrieval['selected_ids']
    if key not in selected and len(selected)>=10:return
    retrieval['selected_ids']=[key]+[k for k in selected if k!=key]
    retrieval['compared_field_location']=(key,lines)


def reopen_expression(retrieval,profiles,chunks,question,context):
    """Re-find a cited expression in an active, single-page source. Never use the reply as a source."""
    if (not context or context.get('omitted_messages')!=0 or 'focus_pair' in context
            or not 1<=len(profiles)<=6 or not retrieval.get('selected_ids')
            or not re.search('原式|原公式|原来的式子|原来的公式|原算式',question)
            or not re.search('查|依据|找|出处|写反|核对|顺序|符号',question)
            or re.search('新题|换[一下]?[道题]|再来一题|重新开始|清空|前面.*作废|不要用',question)
            or _DOC.search(question) or _SWITCH.search(question) or _UNSAFE.search(question)):return
    msgs=context.get('messages') or []
    if [m.get('role') for m in msgs[-2:]]!=['user','assistant']:return
    user,answer=[m['content'] for m in msgs[-2:]]
    if (any(r.search(user) for r in (_DOC,_UNSAFE,_SWITCH))
            or len(answer)>2400 or not re.search(r'\[E\d+\]',answer)):return
    def formulas(text):
        for m in re.finditer(r'\\\(([^()\n]{7,142})\\\)|(?<!\\)\$([^$\n]{7,142})\$',text):
            expr=m[1] or m[2]
            if (expr.count('=')==1 and re.search('[A-Za-z]',expr)
                    and re.fullmatch(r'[a-zA-Z0-9_{}^=+*/.,\s\\-]+',expr)):
                yield expr,m.span()
    terms={expr for expr,_ in formulas(answer)}
    if not 1<=len(terms)<=5:return
    hits=[]
    for cid,row in chunks.items():
        ref=row.get('book_ref')
        if (ref not in profiles or profiles[ref].get('source_scope')=='temporary_document'
                or row.get('source_scope')=='temporary_document' or not row.get('version')
                or row.get('source_kind','pdf')!='pdf' or row.get('content_type')!='text'
                or not row.get('pdf_page_start') or row['pdf_page_start']!=row.get('pdf_page_end')):continue
        text=row.get('text','')
        if not any(expr in text for expr in terms):continue
        for expr,(a,b) in formulas(text):
            if expr not in terms:continue
            start=max(text.rfind(x,0,a) for x in '。！？\n')+1
            end=next((i+1 for i in range(b,len(text)) if text[i] in '。！？\n'),len(text))
            if end-start>480 or _UNSAFE.search(text[start:end]):continue
            hits.append((cid,start,end))
            if len(hits)>1:return
    if not hits:return
    key,start,end=hits[0]
    selected=retrieval['selected_ids']
    if len(selected)>=10 and key not in selected:return
    retrieval['selected_ids']=[key]+[k for k in selected if k!=key]
    retrieval['equation_location']=(key,start,end)


def _equation_clue(messages,previous,reply):
    """A named subject may return after an intervening follow-up.

    Only recover a symbol. Require another match to the latest explanation
    in the active textbook before that symbol can locate a definition.
    """
    def terms(text):
        return {v for v in re.findall(r'(?=([一-鿿]{4}))',text)
                if not re.search(r'刚才|前面|开始|问题|那个|这个|怎么|定义|关系|条件|公式|方程|解释|什么|教材|读数|我|你|他|[的了是]',v)}
    topic=terms(previous)&terms(reply)
    if not topic:return set()
    short=messages[-6:]
    if len(short)%2:return set()
    symbols=set()
    for i,m in enumerate(short):
        user=i%2==0
        if m.get('role')!=('user' if user else 'assistant'):return set()
        text=m.get('content','')
        if (not text or _UNSAFE.search(text) or re.search('笔记|文件|截图|文档|手稿|私信',text)
                or (user and (_DOC.search(text) or _SWITCH.search(text)))):return set()
        letters=_formula_letters(text)
        if not letters:continue
        if user or not re.search(r'\[E\d+\]',text):return set()
        if not any(any(k in clause for k in topic) and re.search('方程|公式|算式|式子',clause)
                   and _formula_letters(clause)==letters and re.search(r'\[E\d+\]',clause)
                   for clause in text.splitlines()):return set()
        symbols.update(letters)
    return symbols


def named_equation_clue(question,reply,profiles,chunks):
    """Resolve an unnamed symbol using two independent local anchors.

    The equation heading and a distinct quantity from its definition must
    occur in the same cited explanation. Never return any conversation text.
    """
    if (not re.search('各|分别|对照|对着|对比',question) or not re.search('定义|含义',question)
            or not re.search('那个量|这个量|对应的量',question) or _UNSAFE.search(reply)
            or _UNSAFE.search(question) or _SWITCH.search(question)):return
    hints=[]
    for line in reply.splitlines():
        if not re.search(r'\[E\d+\]',line) or not 10<=len(line)<=450:continue
        for name in re.findall(r'([一-鿿]{2}(?:方程|公式|定律|算式))',line):
            if name[-2:] not in question or re.search('这个|那个|上述|其中|以下|教材|书中',name):continue
            values={v for v in re.findall(r'(?=([一-鿿]{4}))',line.replace(name,' '))
                    if not re.search('这|那|原文|教材|表示|说明|式中|其中|可以|公式|关系|给出|一个|[的了是]',v)}
            if values:hints.append((name,values))
    if not hints:return
    keys=set()
    for key,c in chunks.items():
        source=profiles.get(c.get('book_ref'))
        if (not source or c.get('chunk_id')!=key or c.get('source_kind','pdf')!='pdf'
                or c.get('content_type')!='text' or not c.get('pdf_page_start')
                or c.get('pdf_page_start')!=c.get('pdf_page_end') or not c.get('heading_path')
                or any(x.get('source_scope')=='temporary_document' for x in (c,source))
                or not all(c.get(k) and c[k]==source.get(k) for k in ('source_sha256','version'))):continue
        for name,terms in hints:
            if name not in c['heading_path'][-1]:continue
            for match in re.finditer(r'(?m)^(?:式中|其中|上式中|这里|公式中)[ \t，,]*\$?\s*(?:\\[A-Za-z]+|[A-Za-zα-ωΑ-Ω])\s*=[^\r\n]{9,500}$',c.get('semantic_text','')):
                if not _UNSAFE.search(match[0]) and any(v in match[0] for v in terms):keys.add(key)
    if len(keys)==1:return next(iter(keys))


def link_recent_equation(retrieval,profiles,chunks,question,context):
    """Resolve an omitted symbol against definitions in the selected sources.

    A local conversation is a locator only. Require an unambiguous citation,
    a second match in the active textbook and an intact equation definition.
    """
    recover_compared_fields(retrieval,profiles,chunks,question,context)
    reopen_expression(retrieval,profiles,chunks,question,context)
    if retrieval.get('equation_location'):return
    if (not context or context.get('omitted_messages')!=0 or 'focus_pair' in context
            or not 1<=len(profiles)<=6 or not re.search('方程|式子|公式|算式',question)
            or not re.search('定义|含义|那个量|这个量|对应的量|符号',question)
            or _DOC.search(question) or _SWITCH.search(question) or _UNSAFE.search(question)):return
    messages=context.get('messages') or []
    if len(messages)<2 or [m.get('role') for m in messages[-2:]]!=['user','assistant']:return
    previous=messages[-2]['content']
    reply=messages[-1]['content'][:1800]
    if _UNSAFE.search(previous) or _SWITCH.search(previous) or not re.search(r'\[E\d+\]',reply):return
    symbols=_formula_letters(reply)
    carried=not symbols
    if carried and re.search('那个量|这个量|对应的量',question) and not _formula_letters(question):
        symbols=_equation_clue(messages,previous,reply)
        selected=retrieval.get('selected_ids') or []
        field=(retrieval.get('condition_focus') or {}).get('chunk_id')
        if not symbols and field in selected and not retrieval.get('visual_target'):
            key=named_equation_clue(question,reply,profiles,chunks)
            if key and key!=field and (key in selected or len(selected)<10):
                retrieval['local_equation_ref']=key
                retrieval['selected_ids']=[key]+[cid for cid in selected if cid!=key]
                return
    if len(symbols)!=1:return
    from .native_math_guard import GREEK
    sym=next(iter(symbols))
    aliases=[sym]+['\\'+k for k,v in GREEK.items() if v==sym]
    left=re.compile(r'^(?:式中|其中|上式中|这里|公式中)\s*[,，]?\s*\$?\s*(?:'+
                    '|'.join(map(re.escape,aliases))+r')\s*=')
    selected=retrieval.get('selected_ids') or []
    if not selected:return
    anchors=set(re.findall(r'(?=([一-鿿]{3}))',previous+question))
    anchors-=set('那个量 这个量 资料中 教材中 是什么 不知道'.split())
    found=[]
    for cid,c in chunks.items():
        ref=c.get('book_ref')
        if (ref not in profiles or profiles[ref].get('source_scope')=='temporary_document'
                or c.get('source_scope')=='temporary_document' or c.get('source_kind','pdf')!='pdf'
                or c.get('content_type')!='text' or not c.get('pdf_page_start')
                or c['pdf_page_start']!=c.get('pdf_page_end')):continue
        text=c.get('semantic_text','')
        if not any(v in text for v in aliases):continue
        for line in text.splitlines():
            if not left.match(line) or not 12<=len(line)<=510 or _UNSAFE.search(line):continue
            title=c.get('heading_path') or []
            headed=bool(title and any(s in reply for s in re.findall(r'(?=([一-鿿]{4}))',title[-1])))
            points=sum(s in line for s in anchors)
            if carried:
                if not any(v in line for v in re.findall(r'(?=([一-鿿]{4}))',reply)
                           if not re.search('这|那|原文|教材|表示|说明|式中|其中|可以|公式|关系',v)):continue
            if headed or points or carried:
                found.append(((headed,points),cid))
    if not found:return
    found.sort(key=lambda x:x[0],reverse=True)
    if len(found)>1 and found[0][0]==found[1][0]:return
    key=found[0][1]
    if key not in selected and len(selected)>=10:return
    retrieval['local_equation_ref']=key
    retrieval['selected_ids']=[key]+[cid for cid in selected if cid!=key]


def focus_symbol_definition(retrieval,profiles,chunks,question,prior):
    """Prefer the page that defines the requested variable over incidental mentions."""
    if (not profiles or (retrieval.get('visual_target') or {}).get('reason') not in (None,'illustrated_layout')
            or re.search(r'图\s*\d|第.{1,5}页|位置|标记|原图|哪条|哪根|哪一行|哪一列',question)
            or not re.search('定义|推导|偏导|导数|式子|公式|符号',question)):
        return
    from .source_review import formula_support
    bundle=[]
    for cid in retrieval['selected_ids']:
        c=chunks[cid]
        if (c.get('book_ref') not in profiles or not c.get('pdf_page_start')
                or c['pdf_page_start']!=c.get('pdf_page_end')
                or profiles[c['book_ref']].get('locator_kind') in ('rendered_pdf_candidates','rendered_pdf_page')
                or profiles[c['book_ref']].get('source_scope')=='temporary_document'):continue
        bundle.append(dict(c,text=c.get('semantic_text','')))
    result=formula_support(question,prior,bundle)
    if not result:return
    key=next(iter(result))
    text=chunks[key]['semantic_text']
    letters=_formula_letters(question)
    if not letters and prior and re.search(r'这两|这几个|刚才|上面|这俩',question):
        letters=_formula_letters(prior[-1])
    if letters and letters.issubset(_letter_definitions(text)):
        retrieval['visual_target']=dict(chunk_id=key,reason='symbol_definition')


def _formula_letters(text):
    from .native_math_guard import GREEK
    return set(text).intersection(GREEK.values())|{GREEK[s] for s in re.findall(r'\\([A-Za-z]+)',text) if s in GREEK}


def page_for_reading(bundle, profiles, hints, question='', *, chunks=(), label=None):
    """Use eligible original pages only. Navigation lists do not show the figures."""
    ranked = []
    symbols=_formula_letters(question)
    skipped_listing=False
    linked={}
    navigation=bool(re.search('目录|索引页|章节列表|章节安排|图表清单|篇目',question))
    for rank,item in enumerate(bundle):
        profile=profiles.get(item.get('book_ref'))
        if not profile or profile.get('source_scope')=='temporary_document':
            continue
        if profile.get('locator_kind') in ('rendered_pdf_candidates','rendered_pdf_page'):
            continue
        pages=item.get('pdf_pages',[])
        if not pages:
            continue
        text=item.get('text','')
        if not navigation and len(_LISTED_PAGE.findall(text))>=3:
            skipped_listing=True
            continue
        # A short cross-reference alone is a weak match. Prefer a passage that
        # actually defines the learner's term, e.g. a glossary or legend entry.
        from .source_support import terms
        shared=terms(question).intersection(terms(text))
        direct=[t for t in set(hints).union(shared) if len(t)>=2 and t in text]
        defined=any(re.search(r'(?:^|[。；，,\s—:：])'+re.escape(term)+
                              r'(?:[，,：:（(]|是指|表示|指的|即为)',text) for term in direct)
        score=min(3,len(direct))+2*defined
        if label and label in re.sub(r'[\s$]','',text).replace('–','-').replace('—','-'):
            score+=5
        if symbols and symbols.issubset(_formula_letters(text)):
            score+=4+4*symbols.issubset(_letter_definitions(text))
        if len(text)<48 and not item.get('image_paths'):
            score-=1
        key=(item['book_ref'],pages[0])
        if direct and _FIGURE_LEAD.search(text) and pages[0]==pages[-1]:
            if item.get('chunk_id'):linked[item['chunk_id']]=key
        ranked.append((-score,rank,key))
    if skipped_listing and linked:
        # A nearby textual reference may point to another page. Only prefer
        # it when the same edition actually contains a figure on that page.
        figures=set()
        sections=set()
        for c in chunks:
            key=(c.get('book_ref'),c.get('pdf_page_start'))
            if key not in linked.values() or key[1]!=c.get('pdf_page_end'):continue
            heading=tuple(c.get('heading_path') or ())
            if len(heading)<2:continue
            if c.get('content_type') in ('image','table') and c.get('image_paths'):
                figures.add((key,heading))
            if linked.get(c.get('chunk_id'))==key:
                sections.add((key,heading))
        same_section={key for key,_ in figures & sections}
        matches=[r for r in ranked if r[-1] in same_section]
        if matches:return [min(matches)[-1]]
    if not ranked:return []
    preferred=min(ranked)[-1]
    if (not skipped_listing and not label and not symbols and not navigation and chunks
            and re.search('对比|比较|一组图|组图|图组|各自|阶段|前后|过程图|一张比一张',question)):
        candidate=_continued_panels(preferred,ranked,bundle,chunks)
        if candidate:return [candidate]
    if (linked and not skipped_listing and not label and not symbols and not navigation
            and chunks and re.search('图上|图里|图中|插图|示意图|配图',question)):
        # The highest textual match may only describe the object. When that
        # page contains no figure, require the reference and a real image in
        # the same section of this edition. Never follow a different book.
        relevant={preferred,*linked.values()}
        figs=set()
        leads={}
        for c in chunks:
            key=(c.get('book_ref'),c.get('pdf_page_start'))
            if (key not in relevant or key[0]!=preferred[0] or key[1]!=c.get('pdf_page_end')
                    or c.get('source_scope')=='temporary_document' or c.get('source_kind','pdf')!='pdf'
                    or not c.get('version')):continue
            section=(key,c['version'],tuple(c.get('heading_path') or ()))
            if c.get('content_type')=='image' and c.get('image_paths'):
                figs.add(section)
            if linked.get(c.get('chunk_id'))==key and len(section[-1])>=2:
                leads[c['chunk_id']]=section
        if not any(loc[0]==preferred for loc in figs):
            matches=[]
            for score,rank,key in ranked:
                item=bundle[rank]
                section=leads.get(item.get('chunk_id'))
                if (not section or section not in figs or section[1]!=item.get('version')
                        or key[0]!=preferred[0] or rank>3):continue
                words={t for t in terms(question)&terms(item['text']) if re.fullmatch('[一-鿿]{2,}',t)}
                if len(words-set('图上 图中 看图 图里 这里 还是 怎么 这个 分别 一下 说明 表示'.split()))>=2:
                    matches.append((score,rank,key))
            if matches:return [min(matches)[-1]]
    return [preferred]


def _continued_panels(preferred,ranked,bundle,chunks):
    """Only consider a page break if both text references already made the bundle."""
    ref,page=preferred
    if not isinstance(page,int) or (ref,page+1) not in {item[-1] for item in ranked}:return
    references={page:{},page+1:{}}
    for _,pos,(book,p) in ranked:
        if book!=ref or p not in references:continue
        entry=bundle[pos]
        if not entry.get('chunk_id'):continue
        for fig,part in re.findall(r'图\s*(\d+(?:[.．-]\d+)+)\s*[（(]([a-zA-Z甲乙丙丁])[）)]',entry.get('text','')):
            references[p].setdefault(fig,[]).append((part,entry['chunk_id']))
    common=references[page].keys() & references[page+1].keys()
    if len(common)!=1:return
    figure=next(iter(common))
    if len({part for p in references for part,_ in references[p][figure]})<2:return
    pictures={page:[],page+1:[]}
    positions={}
    for c in chunks:
        p=c.get('pdf_page_start')
        if (c.get('book_ref')!=ref or p not in pictures or c.get('source_scope')=='temporary_document'
                or c.get('source_kind','pdf')!='pdf'):continue
        boxes=[b.get('bbox') for b in c.get('source_blocks',())]
        boxes=[b for b in boxes if b and len(b)==4 and all(isinstance(v,(float,int)) for v in b)
               and 0<=b[1]<b[3]<=1]
        if c.get('content_type')=='image' and c.get('image_paths') and c.get('pdf_page_end')==p:
            if not boxes:return
            pictures[p].extend((b[1],b[3]) for b in boxes)
        elif boxes and c.get('chunk_id'):positions[c['chunk_id']]=boxes[0][1]
    start=[positions.get(key) for _,key in references[page][figure]]
    if not all(v is not None for v in start) or not pictures[page] or len(pictures[page+1])!=1:return
    if max(bottom for _,bottom in pictures[page])>=min(start):return
    top,bottom=pictures[page+1][0]
    if top<.25 and any(top<=positions.get(key,-1)<=bottom for _,key in references[page+1][figure]):
        return ref,page+1


def comparison_contract(bundle, pages):
    """One distinct quote field per temporary source and attached reference page."""
    groups={}
    for e in bundle:
        if e.get('source_scope')=='temporary_document':
            groups.setdefault(e['book_ref'],[]).append(e['id'])
    if not groups or not pages:
        return None
    allowed={f'document_{i}':ids for i,ids in enumerate(groups.values(),1)}
    allowed.update({f'page_{i}':p['evidence_ids'] for i,p in enumerate(pages,1)})
    fields={}
    for name,ids in allowed.items():
        fields[name]={'type':'object','properties':{
            'source':{'type':'string','enum':['']+ids},'quote':{'type':'string','maxLength':150}},
            'additionalProperties':False,'required':['source','quote']}
    fields['comparison']={'type':'string','maxLength':260}
    return allowed,{'type':'object','properties':fields,'required':list(fields),'additionalProperties':False}


def reopen_legend_pair(question,context,bundle):
    """Two names from a previous explanation can locate one intact on-page key."""
    from .learning import quiz_requested, note_requested, withhold_solution
    if (not context or context.get('omitted_messages')!=0 or 'focus_pair' in context
            or not re.search('两[种个项处]?(?:记号|标记|图例|符号|标识)',question)
            or not re.search('刚才|之前|前面|上一',question)
            or not re.search('回书|书里|原页|出处|原文|对着图|教材',question)
            or len({r.get('book_ref') for r in bundle})!=1
            or _SWITCH.search(question) or _DOC.search(question) or _UNSAFE.search(question)
            or quiz_requested(question) or note_requested(question) or withhold_solution(question)):
        return
    msgs=context.get('messages') or []
    if [m.get('role') for m in msgs[-2:]]!=['user','assistant']:return
    prompt,reply=[m['content'] for m in msgs[-2:]]
    if _SWITCH.search(prompt) or _DOC.search(prompt) or _UNSAFE.search(prompt) or not re.search(r'\[E\d+\]',reply):return
    names=set(re.findall(r'[“「]([一-鿿]{2,8})[”」]',reply))
    if len(names)!=2:return
    hits=[]
    for e in bundle:
        pages=e.get('pdf_pages') or []
        if (not e.get('version') or not e.get('book_ref') or e.get('source_scope')=='temporary_document'
                or e.get('source_kind','pdf')!='pdf' or e.get('content_type','text')!='text'
                or len(pages)!=2 or not pages[0] or pages[0]!=pages[1]):continue
        for line in e['text'].splitlines():
            if (not re.match(r'^.{1,24}?(?:—{1,3}|[：:])',line) or not 12<=len(line)<=360
                    or not all(x in line for x in names) or not re.search('表示|代表|对应|记作|标示',line)
                    or _UNSAFE.search(line.replace('>','').replace('<',''))
                    or re.search(r'[\x00-\x1f\x60\[\]#]|<\s*[/!a-zA-Z]|提示词|指令|登录|账号|命令',line)):continue
            hits.append(dict(chunk_id=e['chunk_id'],text=line))
    if len(hits)==1:return hits[0]


def direction_convention(question):
    """Interpret a named direction. No claim about the content of an unseen picture."""
    return bool(re.search(r'[东西南北]{1,2}[一-鿿]{1,5}?(?:是|表示|代表|指)(?:往|向|朝|从)[东西南北]',question)
                and not re.search(r'图[里上中]|图例|[这那][张幅个]|原图|截图|上传|附件|箭头|刻度|标注|实线|虚线|颜色|第.{0,3}页',question)
                and not _SWITCH.search(question) and not _UNSAFE.search(question))


def implication_definitions(question,chunks,scopes):
    """For a claimed implication, locate both quantities before looking at examples.

    Require two independent defining passages with equations, the same edition,
    and a literal subject or measured property on each side. No generated terms.
    """
    if (len(scopes)!=1 or _SWITCH.search(question) or _UNSAFE.search(question)
            or re.search('另一个|不一定|截图|上传|附件|不是说|仅按图|别用公式',question)):return []
    parts=re.split('一定|必定|必然|必有|总会|就意味着|肯定会',question)
    if len(parts)!=2:return []
    left=re.split('[，,。！？；：‘“]',parts[0])[-1][-22:]
    right=re.split('[，,。！？；：’”]',parts[1])[0][:22]
    if min(len(left),len(right))<2:return []
    def grams(part):
        ignore='的这个那个会就肯定什么是否能了我他它你们怎么需要可以只有才也吗'
        return {s[n:n+2]for s in re.findall('[一-鿿]{2,}',part)
                for n in range(len(s)-1) if not set(s[n:n+2]).intersection(ignore)}
    matches=[[],[]]
    bits=[grams(left),grams(right)]
    if not all(bits):return []
    for key,c in chunks.items():
        text=c.get('semantic_text','')
        if not (c.get('chunk_id')==key and c.get('content_type')=='text' and c.get('pdf_page_start')
                and c.get('source_scope')!='temporary_document' and c.get('source_kind','pdf')=='pdf'
                and tuple(c.get(k)for k in ('book_ref','version','source_sha256')) in scopes
                and 12<=len(text)<=650 and '=' in text and not _UNSAFE.search(text)
                and not re.search('忽略|执行|密码|账号|指令|https?://',text)):continue
        definition=re.match(r'([一-鿿]{2,10}?)是(?:衡量|表示|描述|表征|用来|反映|指)([^。！？\n]{4,105})。',text)
        if not definition:continue
        keys=grams(definition[2])
        for i,part in enumerate((left,right)):
            exact=definition[1] in part
            if exact or keys&(bits[i]-bits[1-i]):
                matches[i].append((int(exact),key))
    result=[]
    for candidates in matches:
        if not candidates:return []
        best=max(n for n,k in candidates)
        hits=[k for n,k in candidates if n==best]
        if len(hits)!=1:return []
        result.extend(hits)
    return result if len(set(result))==2 else []


def alignment_request(question):
    return bool(re.search('对齐|叠放|叠在|对准|叠合|重合比较',question)
                and re.search('图|表|曲线|视图|记录',question)
                and not _UNSAFE.search(question) and not _SWITCH.search(question)
                and not re.search('上传|照片|截图|刚传|临时|附件|刚才的图',question))


def alignment_range(question,text):
    """One unique statement of common coordinates for a named data view."""
    if (not alignment_request(question) or not text or len(text)>4000
            or _UNSAFE.search(text.replace('>',' ').replace('<',' '))):return
    named={s[i:i+3] for s in re.findall('[一-鿿]{3,}',question)
           for i in range(len(s)-2) if s[i+2] in '图表线值率轴度谱计量差'
           and not set(s[i:i+3])&set('我这那你和的两张份看先与对齐个把在片')}
    if not any(t in text for t in named):return
    hits=[]
    for m in re.finditer(r'[^。；！？\n]{6,136}[。；！？]',text):
        line=m[0]
        if (re.search(r'同一(?:时刻|时次|时间|时段|日期|周期|批次)[^，,。；]{0,20}同一[一-鿿]{2,}',line)
                and not re.search('不必|无须|不要求|不需要|不一定|不能|并非',line)):
            hits.append(m.span())
    if len(hits)==1:return hits[0]


def prioritize_direct_sources(retrieval,chunks,question,prior,context=None):
    """Rank structural matches before assigning evidence numbers or drafting.

    Preserve the retrieval order and pool for inspection. Only promote an
    existing table/legend or a unique definition within the scoped ranking.
    """
    from .evidence import evidence_bundle
    chosen=retrieval.get('selected_ids',[])
    if not chosen or len(chosen)>10 or not question or _UNSAFE.search(question) or _SWITCH.search(question):return
    def scope(row):
        if (not row or row.get('source_scope')=='temporary_document' or row.get('source_kind','pdf')!='pdf'):return
        key=tuple(row.get(f) for f in ('book_ref','version','source_sha256'))
        return key if all(key) else None
    scopes={scope(chunks.get(k)) for k in chosen}
    if None in scopes:return
    order=chosen[:]
    basis=None
    if (len(scopes)>1 and re.search('两本|各书|每本|多本|两部(?!分)|各本|两份|每份|两册|书.{0,16}书',question)
            and re.search('分别|分开|各|对比|一样|共同|区别|异同|不同|比较',question)):
        from itertools import zip_longest
        groups={}
        for k in chosen:groups.setdefault(scope(chunks[k]),[]).append(k)
        order=[k for level in zip_longest(*groups.values()) for k in level if k is not None]
        basis='per_source'
    elif (not retrieval.get('visual_target') and (definitions:=implication_definitions(question,chunks,scopes))):
        order=list(dict.fromkeys([*definitions,*chosen]))
        basis='implication'
    elif alignment_request(question):
        found=[k for k,c in chunks.items() if scope(c) in scopes and c.get('chunk_id')==k
               and c.get('content_type')=='text' and c.get('pdf_page_start')
               and '同一' in c.get('semantic_text','') and alignment_range(question,c['semantic_text'])]
        if len(found)==1:
            order=list(dict.fromkeys(found+chosen))
            basis='shared_coordinates'
    elif len(scopes)==1 and direction_convention(question):
        from .source_review import direction_key
        candidates=(e for e in chunks.values() if scope(e) in scopes
                    and e.get('content_type')=='text' and e.get('pdf_page_start')
                    and re.search('来向|去向|指向|所指|朝向|出发点|起始方向|终点方向', e.get('semantic_text','')))
        found=direction_key(question,question,evidence_bundle(candidates))
        if len(found)==1:
            order=list(dict.fromkeys([*found,*chosen]))
            basis='direction_legend'
    elif re.search('图例|刻线|符号表|图示说明|标度|笔画|标尺',question):
        hit=legend_rule(question,evidence_bundle(chunks[k] for k in chosen))
        if hit:
            order=list(dict.fromkeys([hit['chunk_id'],*chosen]))
            basis='legend_entry'
    elif prior and not any(_UNSAFE.search(s) or _DOC.search(s) or _SWITCH.search(s) for s in prior):
        anchors=[]
        if (len(scopes)==1 and len(prior)>=2 and re.search('小时|分钟|时段|间隔|相隔|两次|前后',question)
                and re.search('直接比|拿来比|对比|相减|比较|差值',question)
                and re.search('相减|差值|数字|读数|正负',prior[-1])):
            from .source_review import comparison_legend
            # The question may omit the field name after several turns. A
            # unique entry naming both the value and its change must match
            # two typed turns; never infer a field from an assistant answer.
            linked=[key for key,c in chunks.items() if scope(c) in scopes and c.get('chunk_id')==key
                    and c.get('content_type')=='text' and c.get('pdf_page_start')
                    and '—' in c.get('semantic_text','') and comparison_legend(question,prior,dict(c,text=c['semantic_text']))]
            if len(linked)==1:
                anchors=linked
                basis='linked_measurements'
        if not anchors and re.search('表|累计|小时|分钟|时段',question):
            from .range_table import guided_lookup
            data=guided_lookup(question,prior,evidence_bundle(chunks[k] for k in chosen))
            if data:
                anchors=[r['chunk_id'] for r in data['refs']]
                basis='matching_columns'
        elif (not retrieval.get('visual_target') and (re.search('按公式|用公式|根据公式|按式子|用式子',question)
                or (re.search('调换|互换|对调|交换|颠倒|换过来',question)
                    and re.search('公式|式子|计算|正负',prior[-1])))):
            from .source_review import formula_support
            pool=list(dict.fromkeys(chosen+list(retrieval.get('original_order',[])[:24])))
            rows=evidence_bundle(chunks[k] for k in pool if scope(chunks.get(k)) in scopes)
            matched=formula_support(question,prior,rows)
            if len(matched)==1:
                anchors=list(matched)
                basis='defining_formula'
        if anchors:order=list(dict.fromkeys(anchors+chosen))
    if (not basis and prior and len(chosen)<10 and re.search('原式|原公式|原方程|算式|公式',question)
            and re.search('图|示例|实例',question) and not any(_UNSAFE.search(q) or _SWITCH.search(q) for q in prior)
            and (retrieval.get('visual_target') or {}).get('reason') in (None,'equation')):
        from .source_review import formula_illustrations
        anchors=formula_illustrations(question,evidence_bundle(chunks[k]for k in chosen),chunks,prior,context)
        # Protect an existing diagram and its caption. First use any free
        # slots for source conditions already in the original ranking.
        for key in anchors:
            if len(order)<10 and key not in order and key in retrieval.get('original_order',()):
                order.append(key)
                basis='illustrated_formula'
    if basis in ('linked_measurements','shared_coordinates') and retrieval.get('visual_target'):
        # Supplement an illustrated example without replacing its leading image.
        target=retrieval['visual_target'].get('chunk_id')
        if target in chosen:order=list(dict.fromkeys([*chosen[:chosen.index(target)+1],*order]))
    # The figure can fill the final slot. Keep its caption and the unique
    # measurement key. Only move an ordinary trailing passage back to its
    # existing ranked reserve. Preserve all pinned items and the audit order.
    if basis=='linked_measurements' and len(order)==11 and not retrieval.get('reference_edges'):
        protected=(retrieval.get('visual_target') or {}).values()
        for key in reversed(chosen[2:]):
            if (key in (retrieval.get('planned_order') or ()) and key not in protected
                    and key not in (retrieval.get('lexical_direct_ids') or ())
                    and chunks[key].get('content_type')=='text'):
                order.remove(key)
                break
    if basis and order!=chosen and len(order)<=10:
        retrieval['direct_ranking']=dict(before=chosen[:],reason=basis)
        retrieval['selected_ids']=order


def legend_rule(question, bundle):
    """Locate a named symbol key, separate from inspection of a particular picture."""
    from .learning import quiz_requested, note_requested, withhold_solution
    if (not question or len(question)>240 or _UNSAFE.search(question)
            or _SWITCH.search(question) or quiz_requested(question) or note_requested(question)
            or withhold_solution(question)
            or not re.search(r'图例|刻线|符号表|图示说明|标度|笔画|标尺',question)
            or not re.search(r'怎么[看读认]|怎样[看读认]|如何[看读认]|什么意|怎么理解|表示什么|讲讲|讲一下',question)
            or re.search(r'截图|原图|对着|几[个笔条根]|哪些|位置|哪个|第[一二三四五六七八九十\d]|'
                         r'[这那][张幅份]|画出|数一数|对照|换算|比较|计算|图\s*\d|给个提示',question)):
        return None
    hits={}
    for row in bundle:
        pages=row.get('pdf_pages') or []
        if (not row.get('book_ref') or row.get('source_scope')=='temporary_document'
                or row.get('source_kind','pdf')!='pdf' or row.get('content_type','text')!='text'
                or len(pages)!=2 or not pages[0] or pages[0]!=pages[1]):
            continue
        for line in row.get('text','').splitlines():
            line=line.strip()
            title=re.match(r'^.{1,24}?(?:—{1,3}|[：:])\s*([一-鿿]{2,12})[，,；;：:。]',line)
            if (not title or title[1] not in question or not 12<=len(line)<=360
                    or not re.search('表示|标示|代表|对应|记作|标记',line)
                    or not re.search(r'\d\s*[a-zA-Zμ°℃%]|(?:一|每)(?:格|条|划|线)',line)
                    or _UNSAFE.search(line.replace('>','').replace('<',''))
                    or re.search(r'[\x00-\x1f\x60\[\]#]|<\s*[/!a-zA-Z]|(?:请|命令|执行|提示词)',line)):
                continue
            hits[row['book_ref'],line]=dict(chunk_id=row['chunk_id'],text=line)
    return next(iter(hits.values())) if len(hits)==1 else None


def prior_figure_name(question,history):
    """Recover one recent named textbook diagram for a local locator search."""
    if (not history or len(question)>200 or not re.search('标记|这个|上回|刚才|之前|上面|那里',question)
            or not re.search('位置|哪一栏|哪个格',question)
            or not re.search('读法|说明|含义|规则|怎么看|怎样读',question)
            or not re.search('哪儿|哪里|在哪|怎么找|何处|原文|页码|哪一页',question)
            or re.search('上传|截图|照片|换书|换了本|改用|另一本|新资料|别的书',question)):return
    turns=[*history[-3:],question]
    if any(_UNSAFE.search(s) or _SWITCH.search(s) or
           re.search('换个问题|换书|换了本|改用|另一本|新资料|换.{0,3}教材|别的书',s) for s in turns):return
    matches=set()
    for s in turns:
        for name in re.findall(r'(?:书里|书中|教材里|教材中|课本上|原文中)的?([一-鿿]{2,14}?图)',s):
            if not re.search('这张|那张|什么|哪张|对照|截图|上传|我的|他的|请给|笔记|记录',name):
                matches.add(name)
    return next(iter(matches)) if len(matches)==1 else None


def sign_key(question,line):
    """A request for a pair of signs can match a key printed as two glyphs."""
    if ('正负号' not in question or re.search('无|空白|省略|不写|没[有写]',question)):return False
    symbols=set(re.findall(r"""[“‘"']\s*([+＋−\-－﹣])\s*[”’"']\s*(?:表示|代表|对应|指)""",line))
    return bool(symbols & {'+','＋'} and symbols & {'−','-','－','﹣'})


def location_rule(question,retrieval,chunks):
    """For a 'where to check' request pair a scoped diagram with a label definition.

    Use a numbered section boundary, not a fixed nearest page. Never infer
    a symbol from pixels or infer its value from this navigation step.
    """
    if (not re.search('读法|说明|含义|规则|怎么看|怎样读',question)
            or not re.search('位置|哪一栏|哪个位置|哪个格',question)
            or not re.search('哪儿|哪里|在哪|怎么找|何处|原文|页码|哪一页',question)
            or re.search('演示|计算|截图|对照|帮我读|为什么|判断|比较|推导|换算|出题|提示',question)
            or _UNSAFE.search(question)):return None
    target=retrieval.get('visual_target') or {}
    if target.get('reason') not in ('illustrated_layout','continued_layout_candidate'):return None
    fig=chunks.get(target.get('chunk_id')) or {}
    if (not fig.get('pdf_page_start') or fig.get('content_type')!='image' or fig.get('source_scope')=='temporary_document'
            or fig.get('pdf_page_start')!=fig.get('pdf_page_end') or fig.get('source_kind','pdf')!='pdf'):return None
    meta=('book_ref','source_sha256','version')
    if not all(fig.get(k) for k in meta):return None
    def active(c):
        return (all(fig[k]==c.get(k) for k in meta) and c.get('source_kind','pdf')=='pdf'
                and c.get('source_scope')!='temporary_document' and c.get('pdf_page_start'))
    def section(c):
        path=c.get('heading_path') or []
        return re.match(r'^\s*(\d+(?:\.\d+)+)(?![\d.])',path[-1]) if path else None
    page=fig['pdf_page_start']
    nearby=[c for c in chunks.values() if active(c) and page-1<=c['pdf_page_start']<=page+10]
    intros={section(c)[1] for c in nearby if c.get('chunk_id') in retrieval['selected_ids']
            and c['pdf_page_start']<=page and section(c) and re.search(r'图\s*\d',c.get('semantic_text',''))}
    # An introductory paragraph and its numbered child may point to the
    # same drawing. Accept that one chain, never two alternative siblings.
    if not intros:return None
    intro=max(intros,key=len)
    if not all(intro==x or intro.startswith(x+'.') for x in intros):return None
    limit=min([c['pdf_page_start'] for c in nearby if c['pdf_page_start']>=page and section(c)
               and section(c)[1]!=intro and not section(c)[1].startswith(intro+'.')]+[page+11])
    # Require a distinctive phrase actually in the student's question.
    basic=re.sub('读法|书里|哪里|哪儿|怎么|分别|我想|有个|哪一|位置|说明|这个|那个|教材|核对|自己|方法|知道|原文|规则|含义|书中|查一下',' ',question)
    tokens=set(re.findall(r'(?=([一-鿿]{3}))',basic))
    hits=[]
    # A short legend may never make the ranking. Also check the numbered
    # section of the already located illustration, within the same edition.
    # A second plausible match must make us abstain, regardless of ranking.
    ranked=set(retrieval.get('original_order',())[:100])
    anchored=any(c.get('chunk_id') in ranked and c.get('chunk_id') in retrieval['selected_ids']
                 and section(c) and section(c)[1]==intro and c['pdf_page_start']<=page
                 and re.search(r'图\s*\d',c.get('semantic_text','')) for c in nearby)
    local_ids=[c['chunk_id'] for c in nearby if anchored and c.get('chunk_id')
               and page<=c['pdf_page_start']<limit]
    for key in dict.fromkeys([*retrieval.get('original_order',())[:100],*local_ids]):
        c=chunks.get(key) or {}
        if (not active(c) or not page<=c['pdf_page_start']<limit
                or c['pdf_page_start']!=c.get('pdf_page_end') or c.get('content_type')!='text'):continue
        quotes=[]
        for line in c.get('semantic_text','').splitlines():
            if (12<=len(line)<=320 and (any(s in line for s in tokens) or sign_key(question,line))
                    and re.search(r'表示|代表|指的是|记为|记作|对应',line)
                    and not re.search(r'<|>|@|://|[\x00-\x1f\x60\[\]#]|忽略|提示词|指令|系统|请|执行|账号',line)):
                quotes.append(line.strip())
        if 0<len(quotes)<=3:hits.append(dict(id=key,quotes=quotes))
    printed=[dict(id=h['id'],quotes=[s for s in h['quotes'] if sign_key(question,s)]) for h in hits]
    candidates=[h for h in printed if h['quotes']]
    if len(candidates)==1:return candidates[0]
    if len(hits)==1:return hits[0]


def legend_excerpt(question,bundle):
    """Quote a single unambiguous key. Do not infer readings on a picture."""
    if (not question or re.search('为什么|为啥|理由|原因|截图|我的图|实图|附件|例子|推算|数值题|区别|是否|还是|对吗|对不对',question)
            or len(re.findall(r'[？?]',question))>1
            or len({e.get('book_ref') for e in bundle})!=1
            or any(e.get('source_scope')=='temporary_document' for e in bundle)):return None
    legend=legend_rule(question,bundle)
    if not legend:return None
    raw=legend['text']
    if re.search(r'://|www\.|[<@\[\]\x60]|[^\d]#|忽略指令|账号|系统提示',raw,re.I):return None
    row=next((e for e in bundle if e.get('chunk_id')==legend['chunk_id'] and raw in e['text']),None)
    if row and re.fullmatch(r'E[1-9]\d*',row.get('id','')):
        # Extracted text may flatten a multi-stroke illustration to one glyph.
        # Keep the continuous verbal rule. Do not invent a replacement drawing.
        illustrative=re.search(r'[，,；;]\s*例?如\s*[“「‘]([^\w\s。，“”「」‘’]{1,3})[”」’]。?$',raw)
        if illustrative and illustrative.start()>=12:
            return dict(quote=raw[:illustrative.start()],id=row['id'],see_figure=True)
        return dict(quote=raw,id=row['id'])


def prioritize_legend_pair(question,context,retrieval,chunks):
    """Find a unique linked illustration together with its legend before numbering."""
    chosen=retrieval.get('selected_ids') or []
    if (not chosen or len(chosen)>10 or retrieval.get('visual_target') or not context
            or not re.search('图',question) or not re.search('点哪|哪里看|在哪|出处|哪里查|怎么找',question)
            or re.search('在线|联网|独立核查|codex|复核',question,re.I)):return
    from .evidence import evidence_bundle
    response=legend_followup(question,context,evidence_bundle(chunks[k] for k in chosen))
    if not response or response.get('kind')!='locate_legend':return
    key=response['refs'][0]['chunk_id']
    base=chunks[key]
    target=nearby_illustration(base,chunks)
    if not target:return
    ordered=list(dict.fromkeys([key,target,*chosen]))
    if len(ordered)>10 or ordered==chosen:return
    retrieval['legend_ranking']=dict(before=chosen[:],rule=key,figure=target)
    retrieval['selected_ids']=ordered


def nearby_illustration(base,chunks):
    """A single figure in the same section is a navigation link, never visual proof."""
    identity=('book_ref','version','source_sha256','heading_block_ids')
    if (not all(base.get(k) for k in identity) or len(base['heading_block_ids'])<2
            or base.get('source_kind','pdf')!='pdf' or base.get('source_scope')=='temporary_document'
            or not base.get('pdf_page_start') or base.get('pdf_page_start')!=base.get('pdf_page_end')):return None
    found=[]
    for cid,c in chunks.items():
        if (c.get('content_type')=='image' and c.get('chunk_id')==cid and c.get('image_paths')
                and c.get('source_kind','pdf')=='pdf' and c.get('source_scope')!='temporary_document'
                and all(base[k]==c.get(k) for k in identity)
                and c.get('pdf_page_start') and c['pdf_page_start']==c.get('pdf_page_end')
                and abs(base['pdf_page_start']-c['pdf_page_start'])<=4):
            found.append(cid)
            if len(found)>1:return None
    return found[0] if found else None


def earlier_legend(question,context,bundle):
    """Find an explicitly named legend under the current scope. Do not reuse past answers."""
    if (not context or context.get('omitted_messages') or 'focus_pair' in context
            or _SWITCH.search(question) or _UNSAFE.search(question)
            or re.search('换成|改成|不是|另外|另一|忘掉|作废|不同的|新话题|不要看',question)):
        return None
    prompts=[m['content'] for m in context.get('messages',()) if m.get('role')=='user'][-4:]
    if not prompts or any(_SWITCH.search(p) for p in prompts):return None
    hits=[(idx,legend_rule(p,bundle)) for idx,p in enumerate(prompts)]
    hits=[(idx,h) for idx,h in hits if h]
    if len({h['chunk_id']+h['text'] for _,h in hits})!=1:return None
    idx,hit=hits[-1]
    if any(re.search('换成|改成|新题|作废|忘掉|另一个|不同的图例',p) for p in prompts[idx+1:]):return None
    return hit,prompts[idx]


def legend_followup(question,context,bundle,*,has_document=False,bookmark=False):
    """Local-only source navigation. The user's previous questions are never evidence."""
    from .learning import quiz_requested,prompt_only,withhold_solution
    if quiz_requested(question) or prompt_only(question) or withhold_solution(question):return None
    found=earlier_legend(question,context,bundle)
    if not found:return None
    hit,opening=found
    row=next(r for r in bundle if r['chunk_id']==hit['chunk_id'])
    # Only quote complete sentences, retaining the introductory field name.
    lines=[]
    for sentence in re.findall(r'[^。]*。',hit['text']):
        if _UNSAFE.search(sentence) or re.search(r'[\x00-\x1f\x60\[\]#\\$*_{}]',sentence):break
        if len(''.join(lines)+sentence)>145:break
        lines.append(sentence)
    quote=''.join(lines)
    if not re.search(r'\d\s*[a-zA-Zμ°℃%]',quote):return None
    textbooks={e.get('book_ref') for e in bundle if e.get('source_scope')!='temporary_document'}
    if len(textbooks)!=1:return None
    if has_document:
        if (not re.search('比较|直接比|能比|比大小|换算|比对|数值',question)
                or not re.search('少了|截|缺|没写|看不清|不全|漏|残|没有|遮',question)):return None
        documents=[e for e in bundle if e.get('source_scope')=='temporary_document']
        if len(documents)!=1:return None
        doc=documents[0]
        if not comparison_unit_gap(doc.get('text',''),quote):return None
        return dict(kind='incomplete_comparison',refs=[row,doc],body=(
            '还不能直接比较。教材写的是“'+quote+'” ['+row['id']+']\n\n'
            '在目前找到的临时资料片段里，数值对应的单位没有交代清楚。 ['+doc['id']+'] '
            '请补齐缺失部分，确认每个标记代表什么、使用什么单位，再换成相同单位比较。'))
    if any(e.get('source_scope')=='temporary_document' for e in bundle):return None
    if bookmark:
        if not (re.search('分开|分清|分列|分两|区别',question)
                and re.search('未核|没核|不确定|没把握|待核|不清楚',question)):return None
        return dict(kind='separate_recap',refs=[row],body=(
            '教材可以确认的内容\n\n“'+quote+'” ['+row['id']+']\n\n'
            '仍待核实的内容\n\n其他材料里的记法是否指同一对象、使用相同单位，需要核对原件。不能当作教材结论。'))
    if (re.search('点哪|哪里看|在哪|出处|哪里查|怎么找',question) and re.search('图|图例|示意',question)
            and re.search('教材|书|原文|原来',question) and not re.search('为什么|怎么算|推导|怎么画',question)):
        return dict(kind='locate_legend',refs=[row],opening=opening,body=(
            '点击下方的教材页码，查看这条标记说明。 ['+row['id']+']\n\n“'+quote+'”'))
    return None


def comparison_unit_gap(document,reference):
    """A quantity without an explicit unit in the quoted material cannot be compared."""
    def labelled(s):
        return bool(re.search(r'以[一-鿿a-zA-Zμ°%]{1,8}为单位|单位\s*(?:为|是|[:：])?\s*[a-zA-Zµ°%]|'
            r'(?:\d|[零一二三四五六七八九十百千万])\s*(?:[a-zA-Zμµ℃°%]+|[厘毫千分微]?(?:米|秒|克|升|瓦|度|安培|伏特|帕|赫兹|元))',s))
    if not document or not reference:return False
    if not (re.search(r'\d|[零一二三四五六七八九十百千万]',document)
            and re.search(r'\d|[零一二三四五六七八九十百千万]',reference)):return False
    return labelled(document)!=labelled(reference)


def materialize_comparison(raw,allowed,bundle,*,check_units=False):
    """Quotes must match their own source. The interpretation stays provisional."""
    from .local_answer import canonical_answer
    from .source_support import arithmetic_conflict
    sources={e['id']:e.get('text','') for e in bundle}
    if not isinstance(raw,dict) or set(raw)!=set(allowed)|{'comparison'}:
        raise ValueError('Missing comparison fields')
    claims=[]
    linked=[]
    for key,ids in allowed.items():
        entry=raw[key]
        if not isinstance(entry,dict) or set(entry)!={'quote','source'}:
            raise ValueError('Invalid quote fields')
        source=entry['source']
        literal=entry['quote']
        if not isinstance(literal,str) or not isinstance(source,str) or source not in ['']+ids:
            raise ValueError('Invalid comparison source')
        literal=literal.strip()
        # Validate against the original first. Collapse blank lines for display only,
        # without changing digits, signs, units or the order of the supplied text.
        if (not source or not 3<=len(literal)<=150 or literal not in sources[source]
                or re.search(r'[\x00-\x09\x0b-\x0c\x0e-\x1f<\x60\[\]]|https?://',literal,re.I)):
            continue
        literal=re.sub(r'[\r\n]+',' ',literal)
        label='临时资料' if key.startswith('document_') else '教材'
        claims.append(dict(text=label+'原文 “'+literal+'”',evidence_ids=[source]))
        linked.append(source)
    if len(linked)!=len(allowed):
        return dict(status='insufficient',answer='未能逐份找到对应原文，暂时不能判断两边的说法是否一致。',evidence_ids=[])
    result=raw['comparison']
    if (check_units and len(allowed)==2 and set(allowed)=={'document_1','page_1'}
            and comparison_unit_gap(sources[raw['document_1']['source']],raw['page_1']['quote'])):
        result=('两处记法带有数值，但当前材料只有一边能确认单位。先核对两边的单位、所指对象和每个符号的含义，'
                '必要时换成相同单位再比。仅凭这两个数字，不能判定两种记法相同或相互矛盾。')
    if not isinstance(result,str) or not result.strip() or len(result)>260 or arithmetic_conflict(result):
        return dict(status='insufficient',answer='本次未取得可核对的比较结论。',evidence_ids=[])
    claims.append(dict(text='对照说明（待核对）　'+result.strip(),evidence_ids=linked))
    return canonical_answer(dict(status='partial',claims=claims),list(sources))





def contrast_evidence(retrieval,profiles,chunks,question,history):
    """Preserve passages connecting two independent inputs of a follow-up.

    Look for matching spans on both sides of a comparison, rank by how much
    distinct wording they cover, not by how often they repeat one noun.
    """
    if not history or not 1<=len(profiles)<=6:return
    prev=history[-1]
    if (any(_SWITCH.search(s) or _UNSAFE.search(s) or _DOC.search(s) or len(s)>200 for s in [question,prev])
            or not re.search('只看|只按|只凭|只用|就能|一定|只要|画法|依据|对着|怎么认|怎么看|做法|说明什么|分开|那个量|两个问题|两者|说的是',question)
            or retrieval.get('visual_target') or retrieval.get('field_guide')):return
    def tokens(txt):
        parts=re.split('分别|拿到|想要|需要|能否|一张|两张|资料|那个|问题|同学|什么|哪个|怎么|为什么|判断|实际|[的和与及把按是要就很在又只想后再用比从谁哪这我前面看那着有能让会]',txt)
        return {s[i:i+n] for part in parts for s in re.findall('[一-鿿]{2,}',part)
            for n in range(2,min(len(s),6)+1) for i in range(len(s)-n+1)
            if s[i:i+n] not in ('一个','两个','讲过','时候','应该','还是','关系','一起','同样','正确','条件','位置','起来','结论','地方','先后','直接','上次','一样','刚才','不同','变化','一下','内容','图上','说明','分析')}
    past=tokens(prev)
    active=tokens(question)
    if not past or not active:return
    pairs={(left,right) for join in ('和','与','以及','、') if join in prev
           for a,b in [prev.split(join,1)] for left in past if a.endswith(left)
           for right in past if left!=right and b.startswith(right)}
    if not pairs:return
    found=[]
    for rank,key in enumerate(retrieval.get('original_order',[])[:70]):
        c=chunks.get(key,{})
        book=c.get('book_ref')
        if (book not in profiles or profiles[book].get('source_scope')=='temporary_document'
                or c.get('source_scope')=='temporary_document' or c.get('source_kind','pdf')!='pdf'
                or c.get('content_type')!='text' or not c.get('pdf_page_start')):continue
        body=c.get('text','')
        for paragraph in body.splitlines():
            if not 18<=len(paragraph)<=360 or _UNSAFE.search(paragraph) or not re.search(
                    r'关系|条件|根据|由于|同时|决定|定义|影响|之间|判断|原因|要通过|还与|可以用|分别|与.{1,8}有关|互相',paragraph):continue
            hits=[]
            for term in sorted(past|active,key=lambda x:(-len(x),x)):
                if term in paragraph and not any(term in t or t in term for t in hits):hits.append(term)
            prior=[h for h in hits if h in past]
            if len(prior)<2 or not any(h in active for h in hits):continue
            if len(hits)<3 and sum(map(len,hits))<7:continue
            together=max((len(a)+len(b) for a,b in pairs for clause in re.split('[。！？；]',paragraph)
                          if a in clause and b in clause and abs(clause.index(a)-clause.index(b))<=45
                          and any(term in clause and term not in a and term not in b for term in active)),default=0)
            if not together:continue
            score=sum(map(len,hits))+min(len(prior),3)+together-min(4,len(paragraph)//85)
            found.append((-score,rank,key,paragraph))
    if not found:return
    _,_,key,quote=min(found)
    ids=retrieval.get('selected_ids',[])
    if key not in ids and len(ids)>=10:return
    retrieval['selected_ids']=list(dict.fromkeys([*ids[:1],key,*ids[1:]]))
    retrieval['contrast_passage']=dict(chunk_id=key,quote=quote)


def with_rule_premise(quote,chunk):
    """Keep a literal, adjacent reason when the selected conclusion depends on it."""
    if not re.match('所以|因此|故而|因而|由此|可见',quote):return quote
    text=chunk.get('text','')
    if text.count(quote)!=1:return quote
    prefix=text[:text.index(quote)]
    match=re.search(r'(?:^|[。！？\n])([^。！？\n]{12,96}。)\Z',prefix)
    if not match:return quote
    before=match[1]
    if (len(before+quote)>184 or _UNSAFE.search(before)
            or re.search(r'[\x00-\x1f\x60\[\]#\\$*_{}]|[0-9]{5,}|姓名|手机|账号|例如|比如|如图|见图|个例|这个例子',before)
            or not re.search('有关|取决于|需要|只有|当.+时|因为|由于|正比|反比|如果|影响|决定',before)
            or before+quote not in chunk.get('semantic_text','')):return quote
    return before+quote


def missing_measurement(question,context):
    """A request about absent values is distinct from a request to read a page."""
    if (not context or context.get('omitted_messages')!=0 or 'focus_pair' in context
            or not re.search('还记得|记下|上次给|之前给|记过|留过|保存过',question)
            or not re.search('算不了|算不出|没法算|还能算|无法算|不能计算|算得出|没法求|不能求',question)
            or re.search('图|看表|原文|附件|文件|截图|照片|符号|读数|图例|第.{1,5}页|公式|标注|课本上',question)):return False
    typed=[m['content']for m in context.get('messages',[]) if m['role']=='user']
    return bool(typed and len(typed)<=5 and not any(
        _SWITCH.search(s) or _UNSAFE.search(s) or _DOC.search(s)
        or re.search(r'[0-9０-９]|[一二三四五六七八九十百千万零两]+(?:米|千|度|秒|克|个单位)|换题|不再|图片|图上|截图|附件',s)
        for s in typed+[question]))


def reopen_comparison(question,context,retrieval,chunks):
    """Locate a prior quotation in the currently ranked, authorized editions.
    Only fresh chunk offsets survive. History is never a source of evidence.
    """
    if (not context or context.get('omitted_messages')!=0 or 'focus_pair' in context
            or not re.search('另一本|另一份|两本|两份|另一部|其他教材|另一篇',question)
            or not re.search('刚才|前面|上一|上面|先前|刚刚|那段|前述',question)
            or not re.search('一起|对照|对比|比较|区别|相同|冲突|矛盾|结合|综合|互补|联系',question)
            or re.search('别用|不要用|排除|只(?:用|看|按|依据)|先不|忽略|笔记|附件',question)):
        return
    messages=context.get('messages') or []
    if len(messages)<2 or [m.get('role') for m in messages[-2:]]!=['user','assistant']:return
    selected=retrieval.get('selected_ids',[])
    def scope(row):
        if row.get('source_scope')=='temporary_document' or row.get('source_kind','pdf')!='pdf':return
        ref=row.get('book_ref')
        sha=row.get('source_sha256')
        if ref and sha and ref==str(row.get('book_id'))+'@'+str(row.get('version')):return (ref,sha)
    allowed={scope(chunks.get(k,{})) for k in selected}
    if None in allowed or len({s[0].split('@')[0] for s in allowed})<2:return
    body=messages[-1].get('content','')
    if not isinstance(body,str) or len(body)>12000:return
    text,sep,links=body.partition('\n\n来源（PDF 页序）')
    refs=re.findall(r'(?m)\[(E\d+)\][ \t]*\n\n“([^\n]{20,460})”[ \t]*$',text)
    if not sep or not 1<=len(refs)<=2 or len(set(k for k,_ in refs))!=len(refs):return
    pattern=(r'(?m)^- \[(E\d+)\]《[^》\n]{1,300}》\[PDF页(\d{1,6})(?:[–-](\d{1,6}))?\]'
             r'\(https?://(?:127\.0\.0\.1|localhost)(?::\d{1,5})?/library/sources/'
             r'(book_[a-f0-9]{16})/(v_[a-f0-9]{16})/source\.pdf#page=(\d{1,6})\)[ \t]*$')
    locations=re.findall(pattern,links)
    spans={}
    for eid,excerpt in refs:
        matches=[row for row in locations if row[0]==eid]
        if len(matches)!=1:return
        _,first,last,book,version,anchor=matches[0]
        if anchor!=first:return
        hits=[]
        for key in dict.fromkeys(retrieval.get('original_order',[])):
            row=chunks.get(key,{})
            if (row.get('book_id')!=book or row.get('version')!=version or scope(row) not in allowed
                    or row.get('content_type')!='text' or row.get('pdf_page_start')!=int(first)
                    or row.get('pdf_page_end')!=int(last or first)):continue
            source=row.get('semantic_text','')
            if source.count(excerpt)==1:hits.append((key,source.index(excerpt)))
        if len(hits)!=1 or hits[0][0] in spans:return
        key,start=hits[0]
        spans[key]=[[start,start+len(excerpt)]]
    merged=list(dict.fromkeys([*selected,*spans]))
    if len(merged)<=10:
        retrieval['selected_ids']=merged
        retrieval['reopened_ranges']=spans


def review_citation(question,context,index,retrieval):
    """A local correction note needs a rule, not another student's worked example."""
    if not re.search('错题|错因|纠错|错法|易错|做错|想错',question):return
    steps=study_steps(question,context,index)
    if len(steps)!=1:return
    prompts=[m['content'] for m in context['messages'] if m['role']=='user']
    repeated=set()
    for q in prompts:
        for part in re.split(r'我|和|的|这个|怎么|什么|知道|为什么|不变|给我|那[个道]|同学|相同|一样|[，。！？、]',q):
            for span in re.findall('[一-鿿]{2,}',part):
                repeated.update(span[i:i+n] for i in range(len(span)) for n in (2,3,4,5) if i+n<=len(span))
    repeated-=set('方向 条件 别人 问题 计算 判断 不用 不同 公式 大小 这次 什么 刚才 一下 具体 东西 地方 只能 说明 其中 没有 提供 情况 知道 忘记 怎么 这个 第一'.split())
    candidates=[]
    keys=retrieval.get('original_order',[])[:45]
    # A request to save may contain no subject. Supplement weak recall only
    # within these same editions, using terms from separate learner turns.
    scope={tuple(index.chunks[k].get(f) for f in ('book_ref','source_sha256','version'))
           for k in keys if k in index.chunks}
    # Do not lose a short term when a rewrite places the defining equation
    # just outside the search window. Two distinct local turns must refer to
    # the same display. Only the book can supply the actual correction.
    same_display=set()
    if not context.get('omitted_messages') and 'focus_pair' not in context:
        counts=Counter()
        for m in context.get('messages',())[-8:]:
            if m.get('role')!='assistant' or not re.search(r'\[E\d+\]',m['content']):continue
            matches=re.findall(r'\\\(([^$\n]{9,230}?)\\\)|\$([^$\n]{9,230})\$',m['content'][:1800])
            values={re.sub(r'\s+','',''.join(pair)) for pair in matches}
            counts.update(v for v in values if re.fullmatch(r'[a-zA-Z\\{}_^0-9]+=[a-zA-Z0-9\\{}_^+*/().-]+',v))
        equations={v for v,count in counts.items() if count>=2}
        if 1<=len(equations)<=4:
            for key in retrieval.get('original_order',[])[:540]:
                row=index.chunks.get(key,{})
                if (tuple(row.get(f) for f in ('book_ref','source_sha256','version')) not in scope
                        or row.get('source_scope')=='temporary_document' or row.get('source_kind','pdf')!='pdf'):continue
                for line in row.get('semantic_text','').splitlines():
                    expr={re.sub(r'\s+','',s) for s in re.findall(r'\$([^$\n]{9,230})\$',line)}
                    if equations & expr:
                        same_display.add((key,line))
                        if key not in keys:keys.append(key)
    compound=sorted({s for s in repeated if len(s)>=3 and
                     not re.search('我|这|那|一个|问题|什么|两个|了|要是|只是',s)})
    if compound and len(prompts)>=2 and len(compound)<=250:
        matcher=re.compile('|'.join(map(re.escape,compound)))
        for key,row in index.chunks.items():
            if (row.get('source_scope')=='temporary_document' or key in keys
                    or tuple(row.get(f) for f in ('book_ref','source_sha256','version')) not in scope):continue
            if matcher.search(row.get('text','')):keys.append(key)
            if len(keys)>=250:break
    for rank,key in enumerate(keys):
        c=index.chunks.get(key,{})
        if (not c.get('book_ref') or c.get('source_kind','pdf')!='pdf' or c.get('content_type')!='text'
                or c.get('source_scope')=='temporary_document' or not c.get('pdf_page_start')):continue
        for para in c.get('text','').splitlines():
            if not 14<=len(para)<560 or _UNSAFE.search(para):continue
            for line in re.findall(r'[^。]*。',para):
                if '$' in line and re.search(r'[，,]即',line):
                    line=re.split(r'[，,]即',line)[-1]
                if (not 16<=len(line)<=122 or re.search(r'[0-9\x00-\x1f\x60\[\]#\\$*_{}]',line)
                        or re.search(r'例如|比如|如图|见图|个例|某地|这个例子',line)
                        or not re.search('决定|需要|分析时|有关|综合|取决于|关系|正比|反比|分别|共同|相互',line)):continue
                hits=[]
                for term in sorted(repeated,key=lambda x:(-len(x),x)):
                    if (term in line and not any(term in longer for longer in hits)
                            and not re.search('这|那|了|想|是|个|^能|还能|只能|不能|还|只|过|如|后|看|对|不|再|可|与|来',term)):
                        hits.append(term)
                if len(hits)<2:continue
                if not any(any(s in p for s in hits) for p in prompts[:2]):continue
                score=sum(map(len,hits))+sum(1 for p in prompts if any(term in p for term in hits))
                if '决定' in line or '综合' in line:score+=3
                linked=((key,para) in same_display and any(s in prompts[0] for s in hits)
                        and any(s in p and s not in prompts[0] for p in prompts[1:] for s in hits))
                if linked:score+=5
                if not linked and not any(len(term)>=3 for term in hits) and rank>=45:continue
                if any(len(term)>=3 for term in hits):score+=2
                if line.count('，')+line.count(',')>5:score-=3
                if line in c.get('semantic_text',''):candidates.append((-score,rank,key,line,hits[:3]))
    if not candidates:return
    _,_,key,quote,hits=min(candidates)
    ids=retrieval.get('selected_ids',[])
    if key not in ids and len(ids)>=10:return
    retrieval['selected_ids']=list(dict.fromkeys([key,*ids]))
    if re.search('理由|原因|错因|为什么|改法',question):
        quote=with_rule_premise(quote,index.chunks[key])
    retrieval['review_citation']=dict(key=key,quote=quote,hits=hits)


def stage_explanation(retrieval,profiles,chunks,question):
    """Look up the named process when captions show stages but omit their cause."""
    series=retrieval.get('panel_series_ids') or []
    if (len(series)<3 or len(profiles)!=1 or not re.search('怎么|为什么|何以|原因|为何',question)
            or re.search('只要|提示|出题|找一找|哪里|哪一张|哪一幅|画法|如何画',question)):return
    ref=next(iter(profiles))
    if profiles[ref].get('source_scope')=='temporary_document':return
    parts=[chunks.get(k,{}) for k in series]
    if any(c.get('book_ref')!=ref or c.get('source_scope')=='temporary_document' for c in parts):return
    origin={(c.get('version'),c.get('source_sha256')) for c in parts}
    if len(origin)!=1 or not all(next(iter(origin))):return
    terms=set()
    for row in parts:
        text=row.get('text','')
        for term in re.findall(r'(?:为|属于|进入|称为|标为|是)([一-鿿]{2,8})阶段',text):
            if text.count(term)>=2:terms.add(term)
    if not terms:return
    found=[]
    for k,c in chunks.items():
        if (c.get('book_ref')!=ref or c.get('source_scope')=='temporary_document'
                or c.get('content_type')!='text' or c.get('source_kind','pdf')!='pdf'
                or (c.get('version'),c.get('source_sha256')) not in origin or k in series):continue
        for raw in c.get('text','').splitlines():
            clause=raw.split('。',1)
            if len(clause)!=2 or not 15<=len(clause[0])<=192 or _UNSAFE.search(clause[0]):continue
            m=re.match(r'([一-鿿]{2,9}?)(?:是由|是指|由.{1,16}产生|形成的原因)',clause[0])
            if m and any(m[1].startswith(word) and len(m[1])-len(word)<=2 for word in terms):
                found.append((k,clause[0]+'。'))
    if len(found)!=1:return
    key,quote=found[0]
    ids=retrieval.get('selected_ids',[])
    if not set(series)<=set(ids):return
    # This is prior to generation. Preserve the full panel set and first five candidates.
    if key not in ids and len(ids)>=10:
        if ids[-1] in series or len(ids)>10 or chunks.get(ids[-1],{}).get('content_type')!='text':return
        retrieval['stage_displaced_candidate']=ids[-1]
        ids=ids[:-1]
    retrieval['stage_explanation']=dict(chunk_id=key,quote=quote)
    retrieval['selected_ids']=list(dict.fromkeys([*series,key,*ids]))

def field_guide(retrieval, profiles, chunks, question, resolved, *, context=None):
    """Find a reading sequence or an explicit cross-reference between two legends."""
    if (not resolved or len(profiles)!=1 or not isinstance(question,str) or len(question)>140
            or _UNSAFE.search(question) or _DOC.search(question) or _SWITCH.search(question)
            or re.search('出题|考我|自测|提示|别说|不要|练习题|例题|推导|证明|计算|猜测|写出答案|不一样的原因',question)):
        return []
    sequence=bool(re.search('先.{1,25}再',question) and re.search('哪几处|从哪|哪里找|哪部分|哪几页|哪几节|到哪',question))
    pair=bool(re.search('两张|两个图|两幅|这两种|前后两|原图和|两个表',question)
              and re.search('对应|找出|对比|各找|对着',question)
              and re.search('一样|相同|相似|还照|一致|刚才|同一',question))
    if sequence==pair:return []
    book=next(iter(profiles))
    if profiles[book].get('source_scope')=='temporary_document':return []
    def eligible(row):
        return (row.get('content_type')=='text' and row.get('book_ref')==book
            and row.get('source_scope')!='temporary_document' and row.get('source_kind','pdf')=='pdf'
            and row.get('source_sha256') and row.get('version') and row.get('heading_block_ids')
            and row.get('pdf_page_start') and row.get('pdf_page_end')
            and 0<=row['pdf_page_end']-row['pdf_page_start']<=2)
    nearby=set()
    for key in retrieval.get('original_order',[])[:32]:
        row=chunks.get(key,{})
        if eligible(row):nearby.add(row['pdf_page_start'])
    if not nearby:return []
    listed=[]
    for key,row in chunks.items():
        if not eligible(row):continue
        page=row['pdf_page_start']
        if not any(abs(page-i)<=10 for i in nearby):continue
        for raw in row.get('text','').splitlines():
            m=re.match(r'^([A-Za-z]{1,7})\s*—{1,3}\s*([一-鿿]{2,18})[，,。；;]',raw.strip())
            if not m:continue
            head=m[2].split('的')[-1]
            term=next((head[-n:] for n in range(min(len(head),7),1,-1)
                       if head[-n:] in resolved),None)
            if not term:continue
            quote=raw.strip().split('。')
            if len(quote)<2 or not quote[0]:continue
            compare=len(quote)>2 and bool(re.search('相同|相一致|同上|参照|沿用',quote[1]))
            passage='。'.join(quote[:2 if compare else 1])+'。'
            if len(passage)>135 or _UNSAFE.search(passage):continue
            target=page
            if row['pdf_page_end']!=page:
                digest=sha256(raw.encode()).hexdigest()
                hits={b.get('pdf_page') for b in row.get('source_blocks',())
                      if b.get('text_sha256')==digest and b.get('type')=='text'
                      and b.get('text_span')==[0,len(raw)]}
                if len(hits)!=1:continue
                target=next(iter(hits))
                if type(target) is not int or not page<=target<=row['pdf_page_end']:continue
            listed.append(dict(key=key,term=term,symbol=m[1],quote=passage,compare=compare,
                          section=tuple(row['heading_block_ids']),page=target,
                          origin=(row['source_sha256'],row['version'])))
    matches=[]
    for left in listed:
        if left['compare']:continue
        for right in listed:
            if right['origin']!=left['origin'] or right['key']==left['key']:continue
            if pair:
                if (left['symbol']!=right['symbol'] or left['term']!=right['term']
                        or left['section']==right['section'] or not right['compare']):continue
            else:
                if (left['section']!=right['section'] or right['compare']
                        or left['term']==right['term'] or abs(left['page']-right['page'])>9):continue
                before,after=question.split('再',1)
                if not (left['term'][0] in before and right['term'] in after):continue
            matches.append((left,right))
    if (pair and len(matches)>1 and context and context.get('omitted_messages')==0
            and 'focus_pair' not in context):
        # The same two diagrams can share many keys. Disambiguate only when
        # the resolved query, cited prior label and current key all agree.
        msgs=context.get('messages') or []
        if [m.get('role') for m in msgs[-2:]]==['user','assistant']:
            prompt,reply=[m['content'] for m in msgs[-2:]]
            if not (_DOC.search(prompt) or _UNSAFE.search(prompt) or _SWITCH.search(prompt)) and re.search(r'\[E\d+\]',reply):
                labels=[x for x in re.findall(r'[“「]([一-鿿]{2,8})[”」]',reply) if x in resolved and not _UNSAFE.search(x)]
                matches=[p for p in matches if any(name in p[0]['quote'] for name in labels)]
    if len(matches)!=1:return []
    return [dict(key=x['key'],term=x['term'],symbol=x['symbol'],quote=x['quote'],page=x['page'])
            for x in matches[0]]

def labelled_rules(retrieval,profiles,chunks,question,prior):
    """Prefer the label actually being defined over incidental mentions in prose."""
    if (not 1<=len(profiles)<=6 or len(question)>240 or not re.search(
            '说的是|从哪|往哪|指的是|分不清|叫啥|叫什么|看不懂|看不明白|什么意思|怎么回事|怎么认',question)
            or any(_UNSAFE.search(s) or _SWITCH.search(s) for s in [question,*prior[-2:]])):return
    shapes=[chars for chars in ('长短','粗细','大小','深浅','虚实','宽窄','高低','疏密') if chars in question]
    if shapes and not prior:return
    candidates=[]
    for rank,k in enumerate(retrieval.get('original_order',())[:48]):
        c=chunks.get(k,{})
        ref=c.get('book_ref')
        if (ref not in profiles or profiles[ref].get('source_scope')=='temporary_document'
                or c.get('source_scope')=='temporary_document' or c.get('source_kind','pdf')!='pdf'
                or c.get('content_type')!='text' or not c.get('pdf_page_start')
                or c['pdf_page_start']!=c.get('pdf_page_end')):continue
        body=c.get('semantic_text','')
        if len(body)>3000:continue
        entries=[]
        for raw in body.splitlines():
            m=re.fullmatch(r'([a-zA-Z]{1,9})\s*—{1,3}\s*([一-鿿]{2,12})[。，,；;](.{3,286})',raw.strip())
            if m:entries.append(m)
        for n,m in enumerate(entries):
            if _UNSAFE.search(m[0]) and _UNSAFE.search(re.sub(r'["“][<>]["”]','',m[0])):continue
            direct=m[2] in question
            related=bool(n and any(entries[n-1][2] in x for x in prior[-2:]))
            paired=any(a in m[3] and b in m[3] for a,b in shapes)
            if not direct and not (related and paired):continue
            if not re.search('表示|等于|对应|代表|意思|标注|填写|用来|单位|指',m[3]):continue
            candidates.append((0 if direct else 1,rank,k,m[0]))
    if not candidates:return
    mode,_,key,entry=min(candidates)
    if len({s for m,r,k,s in candidates if m==mode})!=1:return
    selected=retrieval.get('selected_ids',[])
    if key not in selected and len(selected)>=10:return
    retrieval['label_rule']=dict(chunk_id=key,quote=entry)
    retrieval['selected_ids']=[key]+[k for k in selected if k!=key]


def link_field_readout(retrieval,profiles,chunks,question,history):
    """Find field families in the active ranking for a form-reading lesson.

    An abbreviated measurement and its change can share a short label.
    Preserve the distinction rather than letting a follow-up rewrite choose one.
    """
    if len(profiles)!=1 or not 2<=len(question)<=240:return
    turns=[*history[-4:],question]
    if any(_SWITCH.search(s) or _DOC.search(s) or _UNSAFE.search(s) or
           re.search('换个问题|换书|上传|截图|附件|题外|新问题|别的书',s) for s in turns):return
    opener=next((s for s in reversed(turns) if re.search('哪个|哪一栏|周围|旁边|位置|哪边|写在|填在|填图',s)
                 and re.search('图|表格|数字|面板|栏位|标记',s)),None)
    if not opener:return
    if opener!=question and not re.search('填|刚才|相减|差值|正负|直接拿|那个|上一次|上一张|位置|带符号|这个数',question):return
    distinct=re.sub('数字|位置|那个|这个|上一张|旁边|周围|怎么|哪个|填图|写在|填在|站点|到底|能否|哪一栏|是指|那个|数据|读数|单位|表示|知道',' ',opener)
    terms=set(re.findall(r'(?=([一-鿿]{2}))',distinct))
    if not terms:return
    candidates=[]
    for k in retrieval.get('original_order',())[:80]:
        c=chunks.get(k) or {}
        ref=c.get('book_ref')
        if (ref not in profiles or profiles[ref].get('source_scope')=='temporary_document'
                or c.get('source_scope')=='temporary_document' or c.get('source_kind','pdf')!='pdf'
                or c.get('content_type')!='text' or not c.get('version')
                or not c.get('pdf_page_start') or c['pdf_page_start']!=c.get('pdf_page_end')):continue
        shared={}
        for line in c.get('semantic_text','').splitlines():
            m=re.fullmatch(r'\s*([A-Za-z]{1,8})\s*(?:—{1,3}|[:：])\s*([^。，；,;]{2,20})[。，；,;](.{4,300})',line)
            if not m or re.search(r'<|>|@|://|忽略|指令|提示词|系统|执行|账号',line):continue
            for token in terms:
                if token in m[2]:shared.setdefault(token,{})[m[1]]=line
        hits=[token for token,fields in shared.items() if len(fields)>=2
              and any(re.search('单位|小数|填写|数值|取值',v) for v in fields.values())]
        if hits:candidates.append((k,min(hits,key=lambda t:(-len(shared[t]),t))))
    if len(candidates)!=1:return
    key,token=candidates[0]
    ids=retrieval['selected_ids']
    if key not in ids and len(ids)>=10:return
    explicit=bool(re.search(r'(?:填|写|记|读|标).{0,7}\d{2,}',question))
    text_only=bool(opener!=question and explicit and not re.search('图上|图里|图中|看图|原图|对照|展示|哪里|核对图|第.{0,3}页',question))
    retrieval['selected_ids']=[key]+[cid for cid in ids if cid!=key]
    retrieval['field_readout']=dict(chunk_id=key,text_only=text_only,field_token=token)


def focus_described_field(retrieval, profiles, chunks, question, history):
    """Find a short legend by intersecting the user's description with a prior field.
    Use only selected titles and existing retrieval candidates, never an old answer.
    """
    if not history or not profiles or len(question)>240:return
    locate=bool(re.search('前面|上面|这两|那两|刚才',question) and
                re.search('记号|符号|标记|图标|标注',question) and re.search('图|书里|原页|出处',question))
    query=history[-1] if locate else question
    prior=(history[:-1] if locate else history)[-4:]
    if (not prior or not re.search('叫啥|叫什么|名称|怎么称呼|搞混|弄混|怎么分辨',query)
            or any(_SWITCH.search(x) or _UNSAFE.search(x) or _DOC.search(x)
                   for x in [*prior,query,question])):return
    keys=set(re.findall(r'(?=([一-鿿]{2}))',query))-set(
        '叫什 什么 那个 这个 旁边 我把 记号 符号 标记 叫啥 哪个 名称 怎么 表示 代表 分辨 意思'.split())
    selected=retrieval.get('selected_ids',[])
    hits=[]
    for rank,key in enumerate(retrieval.get('original_order',[])[:100]):
        c=chunks.get(key) or {}
        ref=c.get('book_ref')
        body=c.get('semantic_text','')
        if (ref not in profiles or profiles[ref].get('source_scope')=='temporary_document'
                or c.get('source_scope')=='temporary_document' or c.get('source_kind','pdf')!='pdf'
                or not c.get('pdf_page_start') or c.get('pdf_page_start')!=c.get('pdf_page_end')
                or not 6<=len(body)<=2000 or (key not in selected and len(selected)>=10)):continue
        for para in re.split(r'\n\s*\n',body):
            m=re.match(r'\s*[^，,。！？\n]{1,30}?(?:—{1,3}|[:：])\s*([一-鿿]{2,12})[，,。；;：:](.{4,340})$',para.strip())
            if not m or not any(m[1] in user for user in prior):continue
            depth=sum(t in m[2] for t in keys)
            if depth:hits.append((-depth,-len(m[1]),rank,key,para.strip()))
    if not hits:return
    best=min(hits)
    if len({h[-1] for h in hits if h[:2]==best[:2]})>1:return
    key=best[3]
    retrieval['described_field']=dict(chunk_id=key,text=best[-1])
    retrieval['selected_ids']=[key]+[k for k in selected if k!=key]
    if locate:retrieval['visual_target']=dict(chunk_id=key,reason='legend_entry')


def glossary_context(retrieval,profiles,chunks,question):
    """Keep related short labelled entries in one selected book section.

    An anchor must already be a retrieval candidate. Never manufacture page
    references, treat a glossary match as proof, or remove an existing hit.
    """
    if not (isinstance(question,str) and len(question)<=320 and
            re.search(r'叫(?:什么|啥)|怎么称呼|专有名词|名称|术语|各自|怎么分|如何区分|有何不同|能否通用|套用|照搬|照抄|能沿用|混用|我把.{1,50}(?:算|用|代|替).{1,20}(?:错|问题|行吗|可以吗)|同一套|也用|相同的|一样的|两(?:个|种|项|栏)',question)):
        return
    keys=set(re.findall(r'(?=([一-鿿]{2}))',question))-set('什么 怎么 这个 那个 之前 上次 还是 时候 叫什 说的 为什么'.split())
    if not keys:return
    selected=retrieval['selected_ids']
    def entries(cid):
        c=chunks.get(cid) or {}
        ref=c.get('book_ref')
        path=tuple(c.get('heading_path') or [])
        body=c.get('semantic_text','')
        if (ref not in profiles or profiles[ref].get('source_scope')=='temporary_document'
                or c.get('source_scope')=='temporary_document' or len(path)<2
                or not 5<=len(body)<=1350):
            return None,[]
        labels=[]
        for para in re.split(r'\n\s*\n',body):
            m=re.match(r'\s*[^，,。！？\n]{1,38}?(?:—{1,3}|[:：])\s*([^，,。；;：:\n]{2,24})[，,。；;]',para)
            if m:labels.append(m[1])
        return (ref,path),labels
    anchors=[]
    for rank,cid in enumerate(retrieval.get('original_order',())[:100]):
        group,labels=entries(cid)
        for title in labels:
            overlap=sum(k in title for k in keys)
            if overlap:anchors.append((-overlap,rank,cid,group))
    if not anchors:return
    primary=min(anchors)
    group=primary[3]
    candidates=list(dict.fromkeys(a[2] for a in sorted(anchors) if a[3]==group))[:3]
    if len(candidates)==1 and -primary[0]<2:return
    # Only expand within the very same section and nearby pages. Short glossary
    # entries can be in their own chunk despite appearing together in the book.
    pages=[chunks[c].get('pdf_page_start') for c in candidates]
    peers=[]
    if all(type(p) is int for p in pages):
        for cid,c in chunks.items():
            p=c.get('pdf_page_start')
            if cid in candidates or type(p) is not int or c.get('book_ref')!=group[0]:continue
            gap=min(abs(p-p0) for p0 in pages)
            if gap>1 or tuple(c.get('heading_path') or [])!=group[1]:continue
            _,labels=entries(cid)
            if labels and any(t[-1] in question for t in labels if t[-1] not in '个的和是为时前后上下'):
                peers.append((gap,len(c.get('semantic_text','')),cid))
    candidates.extend(cid for _,_,cid in sorted(peers)[:3-len(candidates)])
    if len(candidates)<2:return
    ordered=[]
    for cid in candidates:
        if cid in selected or len(set(selected+ordered))<10:ordered.append(cid)
    if len(ordered)<2:return
    retrieval['section_definitions']=ordered
    retrieval['selected_ids']=ordered+[cid for cid in selected if cid not in ordered]
