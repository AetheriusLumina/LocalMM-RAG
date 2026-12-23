"""Owner-bound note drafts and source navigation, separate from textbook evidence."""
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import time
import uuid


def _json(value):return json.dumps(value,ensure_ascii=False,allow_nan=False,sort_keys=True,separators=(',',':'))
def _sha(text):return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _cited_ids(text):
    return set(re.findall(r'\bE\d+\b', ' '.join(re.findall(r'\[([^\]\n]+)\]', text))))


def _actor(value):
    if not isinstance(value,str) or str(uuid.UUID(value))!=value:raise ValueError('Expected canonical account/conversation identity')
    return value


def note_context(value):
    """Identity comes from Dify system variables; browser inputs are not selectors."""
    if value is None:return None
    if not isinstance(value,dict) or set(value)!={'owner_id','conversation_id'}:raise ValueError('Invalid note context')
    return {key:_actor(item) for key,item in value.items()}


def _anchor(chunk,evidence):
    keys=('book_id','version','source_sha256','chunk_id')
    if any(not chunk.get(key) or chunk.get(key)!=evidence.get(key) for key in keys):
        raise ValueError('Note source identity differs from registered corpus')
    pages=[chunk['pdf_page_start'],chunk['pdf_page_end']]
    if pages!=evidence.get('pdf_pages') or any(type(p) is not int or p<1 for p in pages) or pages[1]<pages[0]:
        raise ValueError('Note page identity differs from registered corpus')
    text=chunk['semantic_text']
    graphic=None
    if not isinstance(text,str) or not text.strip():
        # A captionless illustration has no quotable text. Pin the source
        # and its original page geometry, never a generated description.
        blocks=chunk.get('source_blocks') or []
        if (text!='' or chunk.get('content_type')!='image' or pages[0]!=pages[1]
                or chunk.get('source_scope')=='temporary_document' or chunk.get('source_kind','pdf')!='pdf'
                or chunk.get('locator_kind','pdf_page')!='pdf_page'
                or not re.fullmatch('[0-9a-f]{64}',chunk['source_sha256'])
                or not re.fullmatch('[0-9a-f]{64}',chunk.get('content_sha256') or '')
                or not isinstance(blocks,list) or not 1<=len(blocks)<=16):
            raise ValueError('Missing original source text')
        for b in blocks:
            box=b.get('bbox') if isinstance(b,dict) else None
            if (not isinstance(box,list) or len(box)!=4 or not all(type(x) in (int,float) for x in box)
                    or not 0<=box[0]<box[2]<=1 or not 0<=box[1]<box[3]<=1 or not b.get('block_id')
                    or b.get('type')!='image' or b.get('pdf_page')!=pages[0]):
                raise ValueError('Missing original figure location')
        graphic=_sha(_json([chunk['content_sha256'],blocks]))
    result={**{key:chunk[key] for key in keys},'evidence_id':evidence['id'],
            'original_chunk_id':chunk.get('original_chunk_id',chunk['chunk_id']),
            'book_title':chunk.get('book_title',chunk['book_id']),'pdf_pages':pages,'text_sha256':_sha(text),
            'source_kind':chunk.get('source_kind','pdf'),'locator_kind':chunk.get('locator_kind','pdf_page'),
            'source_pdf_sha256':chunk.get('source_pdf_sha256',chunk['source_sha256'])}
    if graphic:result['figure_sha256']=graphic
    if chunk.get('locator_kind')=='rendered_pdf_candidates':
        result.update(candidate_pdf_pages=list(chunk['candidate_pdf_pages']),locator_status='candidate_only')
    return result


def topic_parts(text):
    """Local topic matching only. Ignore common teaching and request wording."""
    for span in re.finditer('[一-鿿]{2,}',text[:320]):
        for size in (2,3):
            for start in range(span.start(),span.end()-size+1):
                term=text[start:start+size]
                if (set(term)&set('的这那我你他它么哪吗呢呀啊了和个把是要帮刚再找说请想有点')
                        or re.search('昨天|上次|之前|记录|上回|当时|课堂|笔记|复习|作业|一下|学习|题目|教材|书上|问题|答案|方向|知道|不能|还是|时候|怎么|哪里|同学|图中|看图|开始|位置|换成|如何|今天|条件|思路|核对|一步|看看|出错|容易|当初',term)):
                    continue
                yield start,term


def topic_fingerprints(turns,trace_id):
    """Index repeated words of an explicitly saved lesson, never full messages."""
    from collections import Counter
    counts=Counter()
    for turn in dict.fromkeys(turns[-5:]):
        counts.update({term for _,term in topic_parts(turn)})
    return sorted(_sha(trace_id+'/'+t) for t,n in counts.items() if n>=2)[:40]


_RELATION=re.compile(r'([一-鿿]{1,6}?)(?:正好|恰好|刚好)?(?:沿着|顺着|平行于|垂直于|等于|小于|大于|高于|低于)([一-鿿]{2,7}?)(?:运动|移动|流动|吹|走)?')
_EFFECTS=('为零','为正','为负','不变','增大','减小','变大','变小','增加','减少','相等','相反')


def _bound_revision(change,term,text):
    """A local reminder, never an additional source. Verify the vocabulary together."""
    from .study_task import _UNSAFE
    if (not isinstance(change,dict) or set(change)!={'given','quantity','effect'}
            or not all(isinstance(v,str) for v in change.values()) or change['effect'] not in _EFFECTS):return False
    given=change['given']
    m=_RELATION.fullmatch(given)
    noun=change['quantity']
    return bool(m and re.fullmatch('[一-鿿]{2,8}',noun) and noun[-2:]==term[-2:]
                and not _UNSAFE.search(given+noun)
                and not re.search('老师|同学|名字|联系人|学校|家庭|年龄|电话|住址|手机|邮箱|如果|假如|假设|可能|隐去|公司|我|你|他|她|不|未|别|并非',given+noun)
                and m[1] in text and m[2] in text and noun in text)


def personal_revision(step,messages,index):
    """Remember a limited correction category separately from the cited excerpt.

    Only an explicitly introduced change after the attempt is eligible. Do
    not save a sentence, a free-form reply, a numerical answer or an E id.
    """
    from .study_task import _UNSAFE,_DOC
    if step.get('kind')!='judgement':return
    turns=messages[-8:]
    if len(turns)%2 or any(m.get('role')!=('user' if i%2==0 else 'assistant') for i,m in enumerate(turns)):return
    prompts=[m['content'] for m in turns[::2]]
    changed=[i for i,q in enumerate(prompts) if re.search('忘了说|补充|更正|改成|换成|其实是|说错|改为|重新给|条件变',q)]
    if len(changed)!=1 or any(_DOC.search(q) for q in prompts):return
    n=changed[0]
    if not n or step['term'] not in prompts[n-1] or any(
            re.search('如果|假如|要是|改|换|撤|不是|算错|不对|错误|别|假设|重来',q) for q in prompts[n+1:]):return
    given=re.fullmatch(r'(?:刚才|之前)?(?:忘了说|补充一下|补充|更正一下)[，,：:]([一-鿿]{5,20})[，,。][^，,。]{0,15}[？?]?',prompts[n])
    if not given or not _RELATION.fullmatch(given[1]):return
    reply=turns[2*n+1]['content']
    if _UNSAFE.search(reply):return
    line=reply.strip().split('\n',1)[0]
    # A conditional is usable only when it restates the student's confirmed
    # change verbatim apart from a directional synonym. Retain the original
    # student wording. Another condition or a speculative result stays out.
    restated=re.fullmatch(r'(?:按|根据)你(?:刚才)?补充的条件[，,](?:若|如果)([一-鿿]{4,24})[，,]则(.+)',line)
    if restated:
        def canonical(value):
            return re.sub(r'(?:沿着|顺着|沿)(?:当地)?','沿',value,count=1)
        if canonical(restated[1])!=canonical(given[1]):return
        line=restated[2]
    if (not re.search(r'\[E\d+\]',line) or re.search('如果|假如|假设|未必|可能|不一定|不能确定|不应|不为|若|似乎|或许',line)):return
    # A derivation can state an intermediate result before the change in the
    # requested quantity. Only keep an unambiguous, source-bound label. Never
    # copy the rest of a reply, or turn it into a source.
    pattern=(r'(?:^|[，,。；：:]|可推出|可得出|可知|可得|由此得到|因而|所以|因此|故)'
             r'(?:此时|该处|这里|此处|该点)?([一-鿿]{2,8}?)(?:应判|判|应|应该|将)?('
             +'|'.join(_EFFECTS)+r')(?=[。；，,！ ]|$)')
    if re.search('不可能|并非|未能|不能|暂不|无法|不应|否定|误以为|误判|错在|不是说|不宜|不代表|不可|不意味着',line):return
    choices=[(name,effect) for name,effect in re.findall(pattern,line)
             if name[-2:]==step['term'][-2:]]
    if len(choices)!=1:return
    noun,effect=choices[0]
    entry=dict(given=given[1],quantity=noun,effect=effect)
    if valid_step(dict(step,revision=entry),index):step['revision']=entry


def valid_step(step,index):
    """Only terse learner labels, separate from factual claims and search topics."""
    from .study_task import _UNSAFE
    if not isinstance(step,dict) or set(step)-{'revision'} not in ({'kind','term'},{'kind','term','reason'}):return False
    term=step['term']
    if (step['kind'] not in ('judgement','single_factor') or not isinstance(term,str)
            or not re.fullmatch('[一-鿿]{2,10}',term) or _UNSAFE.search(term)):return False
    if 'revision' in step and (step['kind']!='judgement' or not any(
            c.get('source_scope')!='temporary_document' and c.get('source_kind','pdf')=='pdf'
            and _bound_revision(step['revision'],term,c.get('semantic_text','')) for c in index.chunks.values())):return False
    reason=step.get('reason','')
    if 'reason' in step and (step['kind']!='judgement' or not isinstance(reason,str)
            or not re.fullmatch('[一-鿿]{2,8}',reason) or _UNSAFE.search(reason)
            or re.search('姓名|手机|住址|电话|邮箱|联系人|公司|单位名|老师|同学|名字|口令',reason)):
        return False
    # A short relation in an exercise need not be a true sentence from a book.
    # A position plus a property copied from the learner's own chosen term
    # need not be a literal phrase in the book. Both parts must occur in scope.
    # study_steps also requires the same description in the given exercise.
    split=re.fullmatch(r'([左右上下前后东西南北内外][侧边方端部面])([一-鿿])',reason)
    feature=re.fullmatch(r'([一-鿿]{1,5}([大小长短宽窄厚薄高低深浅快慢密疏强弱远近冷热多少亮暗]))不\2',reason)
    if feature:
        # Store only the stated feature. The learner's decision is separate
        # and is not supported merely because both words occur in a source.
        if re.search('年龄|家庭|住址|收入|姓名|手机|密码|体重|身高|学校|公司|账号',reason):return False
        required={term,feature[1]}
    elif split and term.startswith(split[2]) and len(term)>=2:
        required={term,split[1]}
    else:
        required={term}|{reason[i:i+2] for i in range(len(reason)-1)}
    for c in index.chunks.values():
        if c.get('source_scope')=='temporary_document':continue
        text=c.get('semantic_text','')
        required={token for token in required if token not in text}
        if not required:return True
    return False


def card_checks(record):
    """Build a display aid from a single, cited enumeration in the saved card.

    No generated answer, current chat, or comparison outcome becomes evidence.
    """
    answer=record.get('answer')
    if not isinstance(answer,str) or len(answer)>1800 or not answer.startswith('教材摘录，'):return ''
    cited=re.findall(r'(?m)^“([^“”\n]{12,520})” \[E[1-9]\d*\]$',answer)
    if len(cited)!=1:return ''
    from .study_task import _UNSAFE
    line=cited[0]
    if _UNSAFE.search(line) or re.search('密码|账号|账户|登录|姓名|电话|手机|隐私|指令|网址|链接|命令|忽略|学校|邮箱',line):return ''
    found=re.findall(r'(?:需要通过|需根据|应根据|要结合|需要结合|应综合考虑|应同时考虑|必须考虑)'
                     r'([一-鿿（）()、]{5,84}?)(?:来综合分析|来判断|来分析|进行判断|进行分析|综合判断|来确定|[。；])',line)
    if len(found)!=1:return ''
    items=found[0].split('、')
    if (not 2<=len(items)<=5 or len(set(items))!=len(items)
            or not all(2<=len(v)<=26 for v in items)):return ''
    return '改法是把原文列出的“'+'”“'.join(items)+'”逐项对上。把后来补充的条件放回对应项，先查它会怎样改变结果，再判断原结论是否还成立。'


def attempted_steps(record):
    """Local display only. Never add this text to a source or review request."""
    if not record.get('study_steps'):return ''
    labels=[]
    for step in record['study_steps']:
        term='“'+step['term']+'”'
        if step['kind']=='judgement':
            reason='，理由是“'+step['reason']+'”' if step.get('reason') else ''
            if re.search(r'(.)不\1$',step.get('reason','')):
                method=card_checks(record) or '改法是按照上面的原文逐项核对，再看补充的条件会怎样改变判断。'
                labels.append('你当时只看“'+step['reason']+'”，就判断为'+term+'，这样容易漏看其他条件。'+method)
            else:
                labels.append('你当时把'+term+'作为初步判断'+reason+'。')
            update=step.get('revision')
            if update and any(_bound_revision(update,step['term'],s)
                    for s in re.findall(r'(?m)^“([^“”\n]{12,520})” \[E[1-9]\d*\]$',record.get('answer',''))):
                labels.append('本题订正记录（待核）。“'+update['given']+'”是后来补充的条件。'
                              '当时的改判是“'+update['quantity']+update['effect']+'”。请用上面的原文核对这个条件。')
        else:
            labels.append('你曾认为只看'+term+'就够了。')
    return '上次的尝试（待核）\n\n'+' '.join(labels)+' 这是你当时的思路，仍需对照教材判断。'


def _markdown(record):
    state='待补全的草稿' if record['state']=='pending' else '草稿'
    lines=['# 学习笔记：'+record['question'].replace('\n',' '),'',
           '> '+state+'，未经独立核验；回答状态不代表知识正确。笔记用于定位原文，不是教材证据。','',
           record['answer'],'','## 本条笔记的来源位置','',
           '本条的 E 编号只在本次回答内有效。以下页码是 PDF 页序；生成浏览页另行标明。','']
    if record.get('study_steps'):
        lines[4:4]=[attempted_steps(record),'']
    for source in record['sources']:
        kind='生成浏览页，非原文件页' if source['locator_kind']=='rendered_pdf_page' else 'PDF页序，非印刷页码'
        if source['locator_kind']=='rendered_pdf_candidates':kind='生成PDF候选页，待核验；非精确原文或印刷页'
        page_label='、'.join(map(str,source['candidate_pdf_pages'])) if source['locator_kind']=='rendered_pdf_candidates' else str(source['pdf_pages'][0])+'–'+str(source['pdf_pages'][1])
        # Keep the tested original-page/display links in the answer above;
        # never guess a new proxy route or a page URL from a model suggestion.
        lines.append('- '+source['evidence_id']+'：'+source['book_title']+'；版本 '+source['version']+
                     '；'+kind+' '+page_label+
                     '；原件SHA256 '+source['source_sha256']+'；片段 '+source['original_chunk_id'])
    lines+=['','## 记录信息','',
            '- 笔记ID：'+record['note_id'],'- 生成追踪：'+record['trace_id'],
            '- 来源文本/版本已绑定；是否支持结论仍需核对。','']
    return '\n'.join(lines)


class NotesStore:
    def __init__(self,root):
        self.root=Path(root).resolve();self.root.mkdir(parents=True,exist_ok=True)
        self.db=self.root/'notes.sqlite3'
        with self._connect() as connection:
            connection.execute('CREATE TABLE IF NOT EXISTS notes (note_id TEXT PRIMARY KEY,owner TEXT NOT NULL,trace_id TEXT NOT NULL,content TEXT NOT NULL,digest TEXT NOT NULL,created REAL NOT NULL,UNIQUE(owner,trace_id))')

    def _connect(self):return sqlite3.connect(self.db,timeout=10)

    def capture(self,owner,conversation,question,result,index,*,has_temporary_images=False,study_body=None,origin_digest=None,steps=(),topic_keys=()):
        if has_temporary_images or result.get('status') not in ('answered','partial'):return None
        owner=_actor(owner);conversation=_actor(conversation)
        if not result.get('sources'):return None
        if not isinstance(question,str) or not question.strip() or len(question)>1000:raise ValueError('Invalid note question')
        if not isinstance(result.get('answer'),str) or len(result['answer'])>200000:raise ValueError('Invalid note answer')
        if not isinstance(result.get('trace_id'),str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',result['trace_id']):
            raise ValueError('Invalid note trace identity')
        anchors=[]
        for evidence in result['sources']:
            chunk=index.chunks.get(evidence.get('chunk_id'))
            if chunk is None:raise ValueError('Original note chunk no longer registered')
            if not chunk.get('book_id'):return None # Old unversioned single-book experiments stay outside personal notes.
            anchors.append(_anchor(chunk,evidence))
        cited = _cited_ids(result['answer'])
        allowed={a['evidence_id'] for a in anchors}
        if not cited or not cited<=allowed:raise ValueError('Unknown note citation')
        payload={'owner_id':owner,'conversation_id':conversation,'question':question,'answer':result['answer'],
                 'trace_id':result['trace_id'],'state':'draft' if result['status']=='answered' and not any('figure_sha256' in a for a in anchors) else 'pending','sources':anchors}
        if origin_digest is not None:
            if (not re.fullmatch('[0-9a-f]{64}',origin_digest) or result['status']!='partial'
                    or not question.startswith('复习　') or not result['answer'].startswith('教材摘录，')):
                raise ValueError('Invalid recap identity')
            payload['origin_digest']=origin_digest
        if topic_keys:
            if not origin_digest or len(topic_keys)>40 or not all(re.fullmatch('[0-9a-f]{64}',k) for k in topic_keys):
                raise ValueError('Invalid local topic keys')
            payload['topic_keys']=list(topic_keys)
        if steps:
            if not origin_digest or len(steps)>2 or not all(valid_step(x,index) for x in steps):
                raise ValueError('Invalid private learning record')
            payload['study_steps']=list(steps)
        base_digest = _sha(_json(payload))
        # The engine supplies the whole validated body before host appendices.
        # Never guess where a legacy answer ends, or drop a cited paragraph.
        body_cited = _cited_ids(study_body) if isinstance(study_body, str) else set()
        # On degraded delivery the host may cite extra pages for navigation.
        if (body_cited and result['answer'].startswith(study_body + '\n\n')
                and (body_cited == cited or (result.get('delivery_status') == 'degraded' and body_cited <= cited))):
            payload['study_excerpt'] = study_body
        digest=_sha(_json(payload))
        with self._connect() as connection:
            connection.execute('BEGIN IMMEDIATE')
            existing=connection.execute('SELECT note_id,digest FROM notes WHERE owner=? AND trace_id=?',(owner,result['trace_id'])).fetchone()
            if existing:
                if existing[1] not in (digest, base_digest):raise ValueError('Same trace has conflicting note content')
                identifier=existing[0]
            else:
                identifier=uuid.uuid4().hex
                record={**payload,'note_id':identifier}
                connection.execute('INSERT INTO notes VALUES (?,?,?,?,?,?)',
                    (identifier,owner,result['trace_id'],_json(record),digest,time.time()))
        # SQLite is canonical. A filesystem/export error does not roll back the
        # original answer or invite a second model call. get() regenerates MD.
        record=self.get(identifier,owner)
        folder=self.root/'markdown'/owner;folder.mkdir(parents=True,exist_ok=True)
        path=folder/(identifier+'.md')
        if not path.resolve().is_relative_to(self.root):raise ValueError('Note export escaped its root')
        try:
            with path.open('x',encoding='utf-8') as stream:stream.write(record['markdown'])
        except FileExistsError:pass # User edits cannot overwrite the immutable canonical record.
        return {'note_id':identifier,'state':record['state']}

    def get(self,identifier,owner):
        _actor(owner)
        if not isinstance(identifier,str) or not re.fullmatch(r'[0-9a-f]{32}',identifier):raise ValueError('Invalid note identity')
        with self._connect() as connection:
            row=connection.execute('SELECT content,digest FROM notes WHERE note_id=? AND owner=?',(identifier,owner)).fetchone()
        if row is None:raise KeyError('Note not available')
        record=json.loads(row[0]);payload={key:value for key,value in record.items() if key!='note_id'}
        if record.get('owner_id')!=owner or record.get('note_id')!=identifier or _sha(_json(payload))!=row[1]:
            raise ValueError('Note canonical identity changed')
        return {**record,'markdown':_markdown(record)}

    def originals(self,identifier,owner,index):
        record=self.get(identifier,owner);result=[]
        for anchor in record['sources']:
            chunk=index.chunks.get(anchor['chunk_id'])
            if chunk is None:raise ValueError('Original note source is unavailable')
            current=_anchor(chunk,{'id':anchor['evidence_id'],**anchor})
            if current!=anchor:raise ValueError('Original note source changed')
            result.append({**anchor,'text':chunk['semantic_text']})
        return result
