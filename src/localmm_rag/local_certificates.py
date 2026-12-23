"""Narrow structural proofs for offline routing comparisons."""
from decimal import Decimal
import re
from .source_support import (_COND,_VALUE,_CLAUSE,_OP_MARKERS,_number_text,terms,normalize,
                             sentences,compact,_NEG,_ALWAYS,_bindings)

def quantity_rows(text):
    units=_number_text(text)
    values=[]
    for clause in _CLAUSE.split(units):
        if not clause.strip():continue
        matches=list(_VALUE.finditer(clause))
        if not matches:
            values.append((clause,None,None,None))
        elif len(matches)==1:
            m=matches[0]
            amount=Decimal(m[1].replace('−','-'));unit=(m[2] or '').lower()
            values.append((clause,amount,unit,clause[:m.start()]))
        else:
            values.append((clause,None,None,None))
    return values

def closed_sum(question,raw,sources):
    """Require two uniquely matched subject amounts, a source rule and an exact sum."""
    if (raw.get('status')!='answered' or len(raw['claims'])!=1 or
            re.search(r'分别|为什么|为何|如何|还要|以及|并说明|几时|哪些',question)):
        return False
    row=raw['claims'][0]
    if len(row['evidence_ids'])!=1:return False
    source=sources.get(row['evidence_ids'][0],'')
    if not re.search(_OP_MARKERS['+']+'|合计|加起来|加到一起|合在一起|总量|汇总|净额',question):return False
    if not re.search(_OP_MARKERS['+'],source):return False
    # A short time interval copied by the question and answer is an
    # established frame. All other detected conditionals remain caution flags.
    for condition in _COND.finditer(source):
        interval=re.fullmatch(r'在(?:这|那|同|该)?([0-9一二三四五六七八九十半]+小时)',condition.group())
        if not interval or interval[1] not in question or interval[1] not in row['text']:return False
    if _ALWAYS.search(row['text']):return False
    # A sum cannot certify negated, hypothetical or multi-part requests.
    if re.search(r'去掉|去除|剔除|扣除|忽略|取消|不计|不含|改为|变成|假如|如果|(?:还是|或是)|[？?].+',question):
        return False
    if _NEG.search(row['text']) or re.search(r'若|如果|除非|并非|大概|可能|不一定',row['text']):
        return False
    rows=quantity_rows(row['text'])
    if rows and rows[0][1] is None:
        frame = compact(rows[0][0])
        scope = re.sub(r'^在(?:所述|上述|该)?|(?:之内|内)$', '', frame)
        if len(frame)>20 or not scope or scope not in compact(question):
            return False
        rows.pop(0)
    if len(rows)!=3 or not all(v is not None and unit for _,v,unit,_ in rows):return False
    (_,a,ua,la),(_,b,ub,lb),(final,total,ut,label)=rows
    if ua!=ub or ua!=ut or a+b!=total:return False
    if not re.search(r'合计|总|共|相加|加起来|净',label):return False
    if re.search(r'另|扣|实际应|预计|损失|至少|至多|不|约|以上|以下',label):return False
    match=_VALUE.search(final)
    if final[match.end():].strip():return False
    # The same-unit entries must form a closed pair in this source. Additional
    # amounts, alternative scenarios, or missing units invalidate the proof.
    source_rows=[(clause,v,label) for clause,v,u,label in quantity_rows(source) if u==ut]
    if len(source_rows)!=2 or sorted(v for _,v,_ in source_rows)!=sorted([a,b]) or a==b:return False
    for label,actual in ((la,a),(lb,b)):
        keys=terms(label);scores=[]
        if not keys:return False
        for s_clause,s_amount,s_label in source_rows:
            shared=keys&terms(s_label)
            scores.append((len(shared)/len(keys),len(shared),s_amount))
        scores.sort(reverse=True)
        # Require distinctly better anchor support, even when two labels
        # share a long descriptive suffix. An exact, unique subject can differ
        # by one distinguishing token.
        exact=[v for _,v,src in source_rows if compact(src)==compact(label)]
        if exact==[actual]:continue
        contained = [v for _, v, src in source_rows if compact(src).endswith(compact(label))]
        if contained == [actual] and keys & terms(question):
            continue
        if scores[0][0]<.5 or scores[0][1]<2 or scores[0][0]-scores[1][0]<.17 or scores[0][2]!=actual:return False
    return True

def explicit_subject(question, raw, sources):
    """Verify a short instruction that repeats the subject of the preceding sentence."""
    if raw.get('status') != 'answered' or len(raw['claims']) != 1:
        return False
    claim = raw['claims'][0]
    if len(claim['evidence_ids']) != 1:
        return False
    phrase = re.fullmatch(r'([\u3400-\u9fff]{2,12}(?:前|后))[，,](?:需要|应当|应)?(?:把|将)'
                          r'([\u3400-\u9fff]{4,18})。?', claim['text'])
    if not phrase or _NEG.search(claim['text']) or _ALWAYS.search(claim['text']):
        return False
    source = sources[claim['evidence_ids'][0]]
    timing, body = phrase.groups()
    if timing not in question:
        return False
    # Try exact boundaries in the source, not a guessed noun/verb split.
    parts = sentences(source)
    for previous, instruction in zip(parts, parts[1:]):
        if not instruction.startswith(timing) or not instruction.endswith('。'):
            continue
        action = instruction[len(timing):-1].lstrip('，,')
        if len(action)<2 or not body.endswith(action):
            continue
        subject = body[:-len(action)]
        if (len(subject)>=2 and subject in question and previous.startswith(subject)
                and previous+instruction in source and not _COND.search(previous)):
            return True
    return False


def supported_parts(question,raw,sources):
    if raw.get('status')!='answered':return False
    # Two or more claim clauses may copy distinct source sentences. Only
    # information already in the cited texts may be joined this way.
    all_parts=0
    for claim in raw['claims']:
        if not claim['evidence_ids']:return False
        parts=[s.strip() for s in _CLAUSE.split(claim['text']) if s.strip()]
        combined=' '.join(sources.get(cid,'') for cid in claim['evidence_ids'])
        if _COND.search(combined) or _ALWAYS.search(combined):return False
        candidates=sentences(combined)
        for part in parts:
            if len(compact(part))<5:return False
            checks=[s for s in candidates if compact(part) in compact(s)
                    and bool(_NEG.search(part))==bool(_NEG.search(s))]
            if not checks:return False
        all_parts+=len(parts)
    return all_parts>=2
