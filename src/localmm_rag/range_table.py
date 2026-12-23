"""Return a scoped table lookup for a student-supplied quantity before drafting."""
import re
from .source_review import _DURATION, _durations, _RANGE_UNITS, table_substitution


def guided_lookup(question,prior,bundle):
    """Local-only lookup with a single unmodified value, at most one column change."""
    if not 1<=len(prior)<=2 or not question or not bundle:return None
    if any(not e.get('book_ref') or e.get('source_scope')=='temporary_document' for e in bundle):return None
    combined=' '.join([*prior,question])
    if (len(combined)>490 or len(_durations(question))!=1 or not re.search('表|分级|等级|档位|哪一栏',combined)
            or not re.search('查|哪一栏|结论|改吗|哪一档|哪一级|怎么分',question)
            or re.search('平均|每小时|速率|大约|不超过|至少|左右|不到|大于|小于|出.{0,3}题|'
                         '提示|别说|不要|不告诉|别告诉|先不|原因|为何|为什么|图|照片|上传|附件|在线|复核|'
                         '对比两本|换书|换个|换一|再问|另外|[<>=]',combined)
            or len(re.findall(r'[？?]',question))>1):return None
    units=sorted(set(_RANGE_UNITS)|set(_RANGE_UNITS.values()),key=len,reverse=True)
    value=r'(?<![\d.+−-])\d{1,8}(?:\.\d{1,5})?\s*(?:'+'|'.join(units)+r')(?![A-Za-z/·每²³])'
    if len(re.findall(value,prior[0]))!=1 or re.search(r'\d',_DURATION.sub('',re.sub(value,'',prior[0]))):return None
    if any(re.search(r'\d',_DURATION.sub('',s)) for s in [*prior[1:],question]):return None
    periods=_durations(combined)
    if len(periods)>2 or not periods:return None
    changes=len(set(periods))==2
    if changes and not re.search('改|换|其实|实际|写错|更正',question):return None
    refs=[]
    lines=[]
    for e in bundle:
        pages=e.get('pdf_pages') or ()
        if (e.get('content_type')!='table' or e.get('source_kind','pdf')!='pdf'
                or len(pages)!=2 or not pages[0] or pages[0]!=pages[1]):continue
        body=table_substitution(question,prior,e)
        if not body:continue
        if changes and len(table_substitution(question,prior,e,cells_only=True))!=2:return None
        if not re.fullmatch('E[1-9][0-9]*',e.get('id','')):return None
        lines.append(body.replace('<','＜').replace('>','＞')+' ['+e['id']+']')
        refs.append(e)
    if not 1<=len(refs)<=3 or len({e['book_ref'] for e in refs})!=1:return None
    if len(refs)>1:
        lines.append('这些是不同表格下的条件结果。还要明确所查的是哪一种量，不能混用。')
    return dict(body='\n\n'.join(lines),refs=refs)


def changed_grids(question,context,rows):
    """Carry both conditional lookups across a duration correction, or neither."""
    from .study_task import _SWITCH,_UNSAFE,_DOC
    if (not context or context.get('omitted_messages')!=0 or 'focus_pair' in context
            or len(_durations(question))!=1 or not re.search('其实|写错|更正|改|实际',question)):return []
    msgs=context.get('messages') or []
    if [m.get('role') for m in msgs]!=['user','assistant','user','assistant']:return []
    first,prev=msgs[0]['content'],msgs[2]['content']
    earlier=msgs[-1]['content']
    if (any(r.search(q) for q in [first,prev,question] for r in [_UNSAFE,_SWITCH,_DOC])
            or not earlier.startswith('若沿用前文的 ') or not earlier.count('若沿用前文的 ')==2
            or len(_durations(prev))!=1 or _durations(prev)==_durations(question)):return []
    candidates=[]
    for row in rows:
        if (not row.get('version') or not row.get('chunk_id') or row.get('content_type')!='table'
                or row.get('source_kind','pdf')!='pdf' or row.get('source_scope')=='temporary_document'):continue
        old=table_substitution(prev,[first],row)
        if old and old.replace('<','＜').replace('>','＞')+' [' in earlier:candidates.append(row)
    if (len(candidates)!=2 or len({(e['book_ref'],e['version']) for e in candidates})!=1
            or len({e['text'] for e in candidates})!=2):return []
    new=guided_lookup(question,[first,prev],candidates)
    if not new or len(new['refs'])!=2:return []
    return [e['chunk_id'] for e in new['refs']]


def eligible_grids(selected,chunks):
    """A recap may use verified tables outside this turn's short ranking."""
    def identity(c):
        return (c.get('book_ref'),c.get('version'),c.get('source_sha256'))
    def native(c):
        return c.get('source_kind','pdf')=='pdf' and c.get('source_scope')!='temporary_document'
    allowed={identity(c) for c in selected if native(c) and all(identity(c))}
    if not allowed:return []
    return [c for key,c in chunks.items() if c.get('content_type')=='table' and c.get('chunk_id')==key
            and native(c) and identity(c) in allowed]


def previous_grid(question,context,rows):
    """Re-open a prior table on an explicit multipart recap. Verify the current edition.

    Previous output is only a navigation hint. All cells and labels must be
    read from a complete current table. The quantity is taken only from
    student turns, never from an assistant's response.
    """
    from .study_task import _SWITCH,_UNSAFE
    if (not context or context.get('omitted_messages') or 'focus_pair' in context
            or not re.search('分档|分级|分组|等级|查表|档位|区间',question)
            or not re.search('总结|拆成|分别|两部分|分开|梳理|归纳',question)
            or re.search('更正|写错|改成|换成|假如|假设|换一|换个|小时|\\d|[0-9]',question)):return {}
    history=context.get('messages',())
    if not 4<=len(history)<=10 or len(history)%2:return {}
    if any(m.get('role')!=('user' if i%2==0 else 'assistant') for i,m in enumerate(history)):return {}
    prompts=[m.get('content','') for m in history[::2]]
    if any(_SWITCH.search(q) or _UNSAFE.search(q) or re.search('上次|笔记|私人|删除|纠错|撤回|隐私|练习题|先别',q)
           for q in [*prompts,question]):return {}
    slots=[i for i,p in enumerate(prompts) if _durations(p)]
    if not slots or not 1<=slots[-1]<=2:return {}
    n=slots[-1]
    if any(re.search(r'改|写错|更正|另|换|\d',p) for p in prompts[n+1:]):return {}
    earlier=history[n*2+1].get('content','')
    if not earlier.startswith('若沿用前文的 '):return {}
    result={}
    for e in rows:
        if (not e.get('chunk_id') or e.get('source_kind','pdf')!='pdf'
                or e.get('source_scope')=='temporary_document' or e.get('content_type')!='table'):continue
        body=table_substitution(prompts[n],prompts[:n],e)
        if not body or body.replace('<','＜').replace('>','＞') not in earlier:continue
        cells=table_substitution(prompts[n],prompts[:n],e,cells_only=True)
        result[e['chunk_id']]=cells
    # Never silently select one of several candidate tables if their bounds differ.
    if len(result)>2 or len({str(r) for r in result.values()})!=len(result):return {}
    return result
