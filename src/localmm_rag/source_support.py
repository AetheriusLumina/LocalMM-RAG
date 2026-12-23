"""Auditable local claim support checks for scoped text review.

A lexical gate can detect missing support and inconsistencies. Its decision is
not a calibrated probability of correctness or a proof of entailment.
"""
import re
import unicodedata
from difflib import SequenceMatcher
from decimal import Decimal, InvalidOperation

_GENERAL = re.compile(r'根据|依据|基于|按照|所选|选择的|上传的|原文|教材|资料|文档|请问|请说明|请解释|请指出|请分别|分别|什么|哪些|如何|是否|是多少|怎么|为什么|为何|情况下|这段|本题|这个|以上|进行|可以|能够|需要|请|以及')
_SOURCE = re.compile(r'(?:根?据|依据|基于|按照?|参考|对照|结合|查阅|参照).{0,15}(?:原文|材料|教材|资料|文档|课本|书中|文中|附件|书里|文件)|(?:原文|材料|文中|书中|教材|文档|资料)(?:中|里)?(?:说|提到|指出|给出|如何|怎么|认为)|\b(?:based on|according to|using)\b.{0,28}\b(?:text|source|book|document|material)',re.I)
_CORRECTION = re.compile(r'纠正|纠错|勘误|更正|答错|说错|有误|不对[，。！]|(?:回答|答案|结论|说法|刚才|上次|之前).{0,12}(?:错了|有错|不对|有问题)|(?:重[新做答算]|再|请|原文|资料|教材|材料).{0,8}(?:复核|复查|核实|核对|核验)|\b(?:recheck|double.check|correct your|verify against)\b',re.I)
_LOCAL_ONLY = re.compile(r'(?:仅|只)(?:用|使用|让|允许|在)?本地(?:模型|回答|作答|处理|运行|生成|推理|检索)|(?:不要|不允许|禁止|别)(?:使用|调用|启用|用)?(?:联网|在线|云端|codex)|(?:offline only|local model only|do not use (?:codex|online))',re.I)
_SPLIT = re.compile(r'(?<=[。！？；!?\n;])|(?<=\.)\s+(?=[A-Z])')
_CLAUSE = re.compile(r'[，,、；;。！？!?\n]+')
_ASK = re.compile(r'以及|并(?:且)?(?:说明|指出|解释|给出|计算|比较)|[；;？?]|[，,](?=(?:还|又|并|也|为什么|如何|应|怎么|哪|是否|有无|什么|如果|若|需要))')
_UNITS = r'(?:公里/小时|米/秒|毫米|厘米|千米|公里|毫升|毫克|千克|公斤|百分比|百分点|摄氏度|小时|分钟|毫秒|秒|帕斯卡|百帕|兆帕|千帕|赫兹|克|米|元|人|个|次|级|天|度|°[CF]?|%|‰|km/h|m/s|mm|cm|km|kg|mg|mL|hPa|kPa|MPa|Pa|Hz|ms|s|h|m|g|K|V|A|W)'
_VALUE = re.compile(r'(?<![A-Za-z_\d.])([+−–-]?(?:\d+(?:\.\d+)?|\.\d+))\s*('+_UNITS+r')?(?!\d)',re.I)
_SIGNALS = (
    ('direction',('升高|上升|增大|增加|较大|高于|大于|超过|higher|increase|greater','降低|下降|减小|减少|较小|低于|小于|lower|decrease|less')),
    ('direction',('向左|偏左|左侧|左边|left','向右|偏右|右侧|右边|right')),
    ('direction',('顺时针|clockwise','逆时针|counterclockwise')),
    ('bound',('至少|不低于|不少于|不小于|大于等于|≥|at least','至多|不高于|不多于|不大于|小于等于|≤|at most')),
)
_NEG = re.compile(r'不能|不会|不是|不可|不得|未能|无法|并非|不(?:会|能|是|存在|等于|适用|需要|应该|应|可)|不应|无须|\b(?:not|never|cannot)\b',re.I)
_COND = re.compile(r'如果|只(?:有|要|当)|仅(?:在|当|当且仅当)|除非|若|当.{1,35}时|在.{1,30}(?:时|条件下|范围内)|前提是|条件是|\b(?:if|unless|provided that|only when)\b',re.I)
_ALWAYS = re.compile(r'一定|必定|必然|总是|始终|任何|一律|无论|所有|必有|\b(?:always|all|necessarily|every)\b',re.I)
_NUMBER_REQUEST = re.compile(r'多少|几(?:米|度|次|人|个|秒|倍)|数值|数量|算出|计算结果|how (?:many|much)',re.I)

def normalize(text):
    return unicodedata.normalize('NFKC',text).casefold()

def compact(text):
    return ''.join(re.findall(r'[\w%°≥≤+−-]+',normalize(text)))

_STOP_WORDS=frozenset('the an and or to for from at by this that these those can could should would is are was were be do does what how which when who it its between also than then have has with without please'.split())
def terms(text):
    parts=re.findall(r'[一-鿿]+|[a-z]{2,}|\d+(?:\.\d+)?',_GENERAL.sub(' ',normalize(text)))
    return {term for part in parts if part not in _STOP_WORDS for term in
            ([part[n:n+2] for n in range(len(part)-1)] if re.match(r'[一-鿿]',part) and len(part)>1 else [part])}

def overlap(needles,haystack):
    return len(needles & haystack)/max(1,len(needles))

def sentences(text):
    return [match.strip() for match in _SPLIT.split(text) if match.strip()]

def source_requested(text):
    return bool(_SOURCE.search(text))

def correction(text):
    return bool(_CORRECTION.search(text)) or text.strip('。！! ').endswith('不对')

def local_only(text):
    from .note_search import separate_sources_request
    return bool(_LOCAL_ONLY.search(text) or separate_sources_request(text))

def _numeric(text):
    return {(number.replace('−','-').replace('–','-').lstrip('+'),(unit or '').lower())
            for number,unit in _VALUE.findall(_number_text(text))}

def _directions(text):
    text=normalize(text).replace('counterclockwise','逆时针')
    # Remove compound comparisons first so '不低于' is never counted as '低于'.
    result=set()
    for kind,pair in reversed(_SIGNALS):
        for pattern in sorted(pair,key=len,reverse=True):
            if re.search(pattern,text):
                result.add((kind,pattern))
                text=re.sub(pattern,' ',text)
    return result

_CALC = re.compile(r'(?<![A-Za-z0-9_.])([+-]?\d+(?:\.\d+)?)\s*('+_UNITS+r')?\s*([+＋−–×÷*/-])\s*([+-]?\d+(?:\.\d+)?)\s*('+_UNITS+r')?\s*[=＝]\s*([+-]?\d+(?:\.\d+)?)\s*('+_UNITS+r')?',re.I)

_OP_MARKERS={'+':r'相加|加上|之和|总和|和为|加法|求和|合计|总计|\+',
             '-':r'减去|相减|差值|之差|减法|向量差|矢量差|[−–-]',
             '*':r'相乘|乘以|乘积|[×*]','/':r'除以|相除|比值|比率|[÷/]'}
def _number_text(text):
    text=normalize(text).replace('−','-').replace('–','-').replace('°c','摄氏度')
    text=re.sub(r'每秒\s*(\d+(?:\.\d+)?)\s*米(?!每|/|平方|立方)',r'\1米/秒',text)
    text=text.replace('米每秒','米/秒').replace('公里每小时','公里/小时')
    # Remove only a simple symbolic assignment and the delimiters around
    # a complete numeric substitution. A chained equality remains invalid.
    text=re.sub(r'(?<![\\a-z\d.=+*/-])\$[a-z](?:_(?:[a-z]|\{[a-z0-9]{1,8}\}))?\s*=\s*'
                r'([+-]?\d+(?:\.\d+)?\s*[+-]\s*[+-]?\d+(?:\.\d+)?\s*=\s*[+-]?\d+(?:\.\d+)?)\$'
                r'(?=\s*(?:米/秒|公里/小时|km/h|m/s)(?![/a-z]))',r' \1',text)
    text=re.sub(r'(正|负)\s*(?=\d)',lambda m:'+' if m[1]=='正' else '-',text)
    text=re.sub(r'\(([+-]?\d+(?:\.\d+)?)\)',r'\1',text)
    replacements={'加上':'+','加':'＋','减去':'-','减':'-','乘以':'*','除以':'/','等于':'='}
    for word,op in replacements.items():
        text=re.sub(word+r'(?=\s*[+−-]?\s*\d)',op,text)
    return normalize(text)

def _calculation(text,question,source):
    normalized=_number_text(text)
    matches=list(_CALC.finditer(normalized))
    if not matches:return None
    for match in matches:
        # A valid first equation is not proof of a later equation or of
        # an unparsed suffix such as a fraction or another operator.
        if (normalized[:match.start()].rstrip().endswith(('+','-','*','/','×','÷','='))
                or normalized[match.end():].lstrip().startswith(('+','-','*','/','×','÷','='))):
            return False
        if not _check_equation(match,question,source):return False
    return True


def _check_equation(match,question,source):
    first,u1,op,second,u2,result,ur=match.groups()
    op={'−':'-','–':'-','×':'*','÷':'/'}.get(op,op)
    known=_numeric(_number_text(question+' '+source))
    # Operands require a same-unit match, or explicit unitless input. The
    # operation itself needs a stated rule; question inputs are assumptions.
    if not re.search(_OP_MARKERS[op],normalize(source+' '+question)):return False
    u1,u2,ur=(u.lower() if u else '' for u in (u1,u2,ur))
    if op in ('+','-'):
        if len({u for u in (u1,u2,ur) if u})>1:return False
        dimension=u1 or u2 or ur
        if any((v.lstrip('+'),u or dimension) not in known for v,u in ((first,u1),(second,u2))):return False
    else:
        if u1 or u2 or ur:return False
        if (first.lstrip('+'),'') not in known or (second.lstrip('+'),'') not in known:return False
    a,b,r=map(Decimal,(first,second,result))
    try:
        return {'+':lambda:a+b,'-':lambda:a-b,'*':lambda:a*b,'/':lambda:a/b}[op]()==r
    except (ZeroDivisionError,InvalidOperation):return False

_LABEL=r'[一-鿿a-zA-Z0-9]{1,15}'
_ORDER=(re.compile('('+_LABEL+')比('+_LABEL+'?)(?:更|略|稍)?(高|低|大|小|长|短|快|慢|多|少|早|晚)(?:出|了|一些)?$'),
        re.compile('('+_LABEL+')(高|低|大|小|长|短|快|慢|多|少|早|晚)于('+_LABEL+')$'))
_OPPOSITE=dict(zip('高大长快多早','低小短慢少晚'))
_ROLE=re.compile('('+_LABEL+')(?:负责|承担|主管|执行|专司|办理)('+_LABEL+')$')

def _bindings(text):
    comparisons=set();assignments=set()
    for part in _CLAUSE.split(normalize(text)):
        part=re.sub(r'^\s*(?:其中|而|则|由|同时)*|\s+','',part)
        for n,pattern in enumerate(_ORDER):
            m=pattern.fullmatch(part)
            if m:
                a,b,d=m.groups() if n==0 else (m.group(1),m.group(3),m.group(2))
                if d not in _OPPOSITE:
                    a,b=b,a
                    d=next((key for key,negative in _OPPOSITE.items() if negative==d),d)
                comparisons.add((a,b,d))
        m=_ROLE.fullmatch(part)
        if m:assignments.add(m.groups())
    return comparisons,assignments

_ORDINAL=re.compile(r'第([0-9一二三四五六七八九十百]+)([天日次项步阶段组批回轮季年周月课道版号条])')
_LOGIC=re.compile(r'并且|而且|同时且|且|或者|或')
def _logic_atoms(clause):
    found=_LOGIC.search(clause)
    if not found:return None
    return ('or' if found[0] in ('或','或者') else 'and',
            terms(clause[:found.start()]),terms(clause[found.end():]))

def local_binding_conflicts(text,source):
    # Do not let a commonplace predicate in one original clause borrow the
    # subject or ordinal from a neighbouring, independent observation.
    original=[compact(c) for c in _CLAUSE.split(source) if c.strip()]
    out=set()
    for clause in [compact(c) for c in _CLAUSE.split(text) if c.strip()]:
        if any(clause in item for item in original):continue
        claim_logic=_logic_atoms(clause)
        ordinals=_ORDINAL.findall(clause)
        if len(ordinals)>=2:
            components={o for item in original for o in _ORDINAL.findall(item)}
            if set(ordinals)<=components and not any(set(ordinals)<=set(_ORDINAL.findall(i)) for i in original):
                out.add('ordinal_or_event_binding_mismatch')
        for item in original:
            source_logic=_logic_atoms(item)
            if claim_logic and source_logic and claim_logic[0]!=source_logic[0]:
                if (len(claim_logic[1]&source_logic[1])>=1 and len(claim_logic[2]&source_logic[2])>=1):
                    out.add('condition_connective_changed')
            extent=0
            for a,b in zip(reversed(clause),reversed(item)):
                if a!=b:break
                extent+=1
            if extent<4:continue
            incoming,prior=clause[:-extent],item[:-extent]
            if (not 1<=len(incoming)<=14 or not 1<=len(prior)<=14 or incoming in prior or prior in incoming):
                continue
            if any(other!=item and other.startswith(incoming) and not other.endswith(clause[-extent:])
                   for other in original):
                out.add('subject_role_mismatch')
    return sorted(out)

def _binding_check(text,source):
    claimed,roles=_bindings(text);actual,defined=_bindings(source)
    reasons=[]
    if any((b,a,d) in actual and (a,b,d) not in actual for a,b,d in claimed):
        reasons.append('comparison_entities_reversed')
    if any((a,p) not in defined and any(subject==a for subject,_ in defined)
           and any(predicate==p for _,predicate in defined) for a,p in roles):
        reasons.append('subject_role_mismatch')
    return reasons,bool(claimed and claimed<=actual or roles and roles<=defined)

def supported_calculation(text,question,quotes):
    joined=' '.join(quotes)
    result=_calculation(text,question,joined)
    if result is not True:return result,set()
    witnesses=set()
    for match in _CALC.finditer(_number_text(text)):
        first,_,op,second,_,_,_=match.groups()
        op={'−':'-','–':'-','×':'*','÷':'/'}.get(op,op)
        operands={first.lstrip('+'),second.lstrip('+')}
        witnesses.update(i for i,quote in enumerate(quotes)
                         if re.search(_OP_MARKERS[op],normalize(quote))
                         or operands&{number for number,unit in _numeric(_number_text(quote))})
    return True,witnesses

_RATE_NUMBER = r'(?<![\w.])([+-]?\d{1,9}(?:\.\d{1,8})?)'
_RATE_EXPRESSION = re.compile(
    _RATE_NUMBER + r'\s*(?:圈|转|件|次|个|米|千米|公里)?\s*[÷/]\s*'
    r'(\d{1,9}(?:\.\d{1,8})?)\s*(?:秒|分|分钟|小时)?\s*[×*]\s*'
    r'(\d{1,9}(?:\.\d{1,8})?)\s*(?:%|秒/分|分/时|秒/时)?\s*=\s*'
    r'([+-]?\d{1,9}(?:\.\d{1,8})?)(?![\d.])'
)


def verified_substitution(text,question,known_result,quotes):
    """Recover only the numeric work for a result already shown with support."""
    normalized=_number_text(text)
    found=list(_CALC.finditer(normalized))
    if len(found)!=1 or normalized.count('=')!=1:return None
    m=found[0]
    a,ua,op,b,ub,r,unit=m.groups()
    if (not unit or op not in ('+','-') or a==b or ua or ub
            or _calculation(text,question,' '.join(quotes)) is not True
            or normalized[m.end():].lstrip()[:1] not in ('','，',',','。','；',';','）',')')):
        return None
    inputs=[v for v,u in _VALUE.findall(_number_text(question)) if u.lower()==unit.lower()]
    if len(inputs)!=2 or sorted(inputs)!=sorted([a,b]):return None
    if (r.lstrip('+'),unit.lower()) not in _numeric(known_result):return None
    # A bare minus or a hyphen in a page range is not an arithmetic rule.
    rule=r'相加|加上|之和|总和|求和' if op=='+' else r'减去|相减|差值|之差|向量差|矢量差'
    witness=next((i for i,q in enumerate(quotes) if re.search(rule,q)
                  and not re.search('不要|不能|不可|不宜|不得|错误|不适用|并非|无须',q)),None)
    if witness is None:return None
    return m.group(),witness,re.search(rule,quotes[witness]).group()


def arithmetic_conflict(text):
    """Check the numeric equality of a written ratio scaled by a factor."""
    for match in _RATE_EXPRESSION.finditer(normalize(text)):
        prefix = normalize(text)[:match.start()].rstrip()
        suffix = normalize(text)[match.end():].lstrip()
        if prefix.endswith(('/', '*', '+', '-', '−', '÷', '×')) or suffix.startswith(('+', '-', '−', '×', '÷', '*', '/')):
            continue
        a, b, factor, stated = map(Decimal, match.groups())
        if not b:
            return '草稿的算式出现了零分母，无法得到有效结果。'
        actual = a * factor / b
        # Respect the displayed precision when the quotient needs rounding.
        if abs(stated - actual) > Decimal('0.5').scaleb(stated.as_tuple().exponent):
            return f'按草稿列出的数字复算，{a} ÷ {b} × {factor} ≈ {actual:.8g}，与草稿中的 {stated} 不符。'
    return None


_COUNT = re.compile(r'(?<![第零〇一二两三四五六七八九十百千万])([一二两三四五六七八九十]{1,3})(个|次|件|人|台|天|枚|张|条|份|本|组)(?![人性别])')


def _count_phrases(text):
    """Match written counts conservatively, keeping their classifier and noun."""
    return {m[0] + text[m.end():m.end()+2].strip('，。；！？ ,;')
            for m in _COUNT.finditer(text)}


def _claim_check(text,ids,sources,question):
    units=[(cid,sentence) for cid in ids for sentence in sentences(sources.get(cid,''))]
    if not units:
        return {'evidence_ids':ids,'reasons':['no_cited_text']}
    cterms=terms(text)
    cid,nearest=max(units,key=lambda row:overlap(cterms,terms(row[1])))
    packed=compact(text);original=compact(nearest)
    direct=bool(packed and packed in original)
    coverage=overlap(cterms,terms(nearest))
    ordered=SequenceMatcher(None,packed,original,autojunk=False)
    aligned=sum(block.size for block in ordered.get_matching_blocks())/max(len(packed),1)
    reasons,binding_matches=_binding_check(text,nearest)
    reasons.extend(local_binding_conflicts(text,'。'.join(sources.get(cid,'') for cid in ids)))
    if not binding_matches and _calculation(text,question,nearest) is not True and not direct and (coverage<0.57 or aligned<0.5):
        reasons.append('weak_claim_span')
    calculated=_calculation(text,question,nearest)
    if calculated is False or arithmetic_conflict(text):reasons.append('arithmetic_not_verified')
    source_numbers=_numeric(nearest)
    if _count_phrases(text) and not _count_phrases(text) <= _count_phrases(nearest):
        reasons.append('quantity_or_unit_unverified')
    for number,unit in _numeric(text):
        if calculated is not True and (number,unit) not in source_numbers and not (not unit and any(v==number for v,u in source_numbers)):
            reasons.append('quantity_or_unit_unverified')
            break
    claim_dirs=_directions(text);source_dirs=_directions(nearest)
    if claim_dirs and not binding_matches and (not claim_dirs<=source_dirs or (not direct and aligned<0.86)):
        reasons.append('direction_or_comparison_unverified')
    if bool(_NEG.search(text))!=bool(_NEG.search(nearest)) and (not direct or _NEG.search(nearest)):
        reasons.append('polarity_mismatch')
    if _COND.search(nearest) and not _COND.search(text):
        reasons.append('source_condition_missing')
    if _COND.search(text) and not direct and (not _COND.search(nearest) or aligned<0.8):
        reasons.append('draft_condition_unverified')
    if _ALWAYS.search(text) and not _ALWAYS.search(nearest):
        reasons.append('unsupported_universal')
    # Direct containment alone does not resolve reordered operands or a source
    # with several unrelated values. Require a near-ordered span for quantities.
    if _numeric(text) and calculated is not True and not direct and aligned<0.82:
        reasons.append('quantity_binding_unclear')
    return {'evidence_ids':ids,'matched_id':cid,'span':nearest[:300],
            'explicit_arithmetic_verified':calculated,'lexical_coverage':round(coverage,3),'ordered_coverage':round(aligned,3),
            'reasons':list(dict.fromkeys(reasons))}

def uncovered_subquestions(question, answer, original=None, *, navigation=False, all_sources_linked=False):
    """Flag missing subjects in separate requests. A match is not proof of truth."""
    content = terms(answer)
    missing = []
    for wording in dict.fromkeys([question, original or question]):
        parts = [p.strip() for p in re.split(r'[？?；;\n]+', wording) if p.strip()]
        if len(parts) < 2:
            continue
        topics = []
        for item in parts:
            if re.fullmatch(r'(?:请)?(?:先)?(?:让我|我想|我来|我先)(?:先)?自己(?:改|试试|想想|做|算|纠正|来)[。！! ]*',item):
                continue
            if (navigation and all_sources_linked and re.fullmatch(
                    r'(?:可以|能否|能不能|能|请|麻烦)?(?:(?:分别|各自?|逐一)(?:给我|给出|给|列出|附上|提供)|'
                    r'(?:给我|给出|给|列出|附上|提供)(?:各自|两者|二者|双方)的?(?:具体|对应的?)?)'
                    r'(?:一[个处条份])?(?:可以|可|能)?(?:点开|打开|点击|跳转|点回去)?的?'
                    r'(?:原文|原页|原书|来源|出处)?(?:链接|位置|出处|来源|原页)(?:吗|呢)?[。！! ]*',item)):
                continue
            if navigation and re.fullmatch(
                    r'(?:我想|请让我|让我|我准备)(?:自己)?(?:点开|点进去|打开|跳到|翻到)'
                    r'(?:链接|出处|原文|原页|来源)?(?:自己)?(?:核对|看|读|查证|对照)(?:一下|一遍|看)?[。！! ]*',item):
                continue
            field_query=re.fullmatch(r'(?:我)?(?:忘了|忘记了|想不起来|不记得|想问|不知道)?[这那该](?:一|个)?(栏|项|列|行|字段)(?:叫(?:什么|啥)(?:名字|名称)?|的?名称是什么)[。！! ]*',item)
            if field_query and re.search(r'[“「『"][^”」』"\n]{2,24}[”」』"]'+field_query[1]+r'[^\n]{0,190}\[E\d+\]',answer):
                continue
            # Keep short subject names. Ignore pronoun-only follow-ups, not
            # independent subjects lost during conversation rewriting.
            subject = re.sub(r'^(?:那|还有|那么|另外|还想问|请问|还有一个问题|再问一下|再问|请说说)+', '', item)
            subject = re.sub(r'(?:是多少|多少|有没有记录|有记录吗|是否有记录|是什么|如何|怎么|为什么|呢|吗|呀|啊)+$', '', subject)
            keywords = {t for t in terms(subject) if len(t) > 1 and not t.isnumeric()}
            if keywords and subject not in ('那个','这个','刚才','然后','接着','是这样','对不对'):
                topics.append((item, keywords))
        if len(topics) < 2:
            continue
        for item, keywords in topics:
            if keywords.isdisjoint(content) and item not in missing:
                missing.append(item)
    return missing


def assess_support(question,raw,bundle,*,original_question=None):
    """Return machine-readable review reasons and per-claim diagnostics."""
    by_id={row['id']:row['text'] for row in bundle}
    claims=(raw or {}).get('claims',[])
    status=(raw or {}).get('status','unavailable')
    reasons=[]
    if correction(original_question or question) or correction(question):reasons.append('explicit_correction')
    if status!='answered':reasons.append('local_'+status)
    checks=[]
    for n,claim in enumerate(claims):
        # Each sentence is supported by the citations of its own validated claim.
        for statement in sentences(claim['text']):
            result=_claim_check(statement,claim['evidence_ids'],by_id,question)
            checks.append({'claim_index':n,**result})
            reasons.extend(result['reasons'])
    answer=' '.join(c['text'] for c in claims)
    fragments=[p.strip() for p in _ASK.split(question) if len(terms(p))>=2]
    coverage=[]
    if claims and status in ('answered','partial'):
        cited=' '.join(by_id.get(cid,'') for c in claims for cid in c['evidence_ids'])
        for item in fragments:
            qterms=terms(item)
            a=overlap(qterms,terms(answer));s=overlap(qterms,terms(cited))
            coverage.append({'item':item,'answer_overlap':round(a,3),'evidence_overlap':round(s,3)})
            if s==0 or (a==0 and len(qterms)>=4):reasons.append('request_topic_unmatched')
            if _NUMBER_REQUEST.search(item) and not (_numeric(answer) or _count_phrases(answer)):
                reasons.append('requested_quantity_missing')
    # A cited statement that the source explicitly withholds a requested
    # conclusion is a deliverable limitation, even when the model labels it
    # insufficient. Mere absence from retrieval does not satisfy this rule.
    limits=r'未提供|没有给出|未说明|没有说明|未给出|无法(?:估算|判断|确定|计算|推断)|不能(?:估算|推算|确定|计算|推断)|不足以|不可(?:计算|推算|确定)|not (?:provided|specified|determined)'
    grounded_limitation=bool(status in ('insufficient','partial','answered') and checks
        and re.search(limits,answer,re.I) and all(c.get('matched_id') and not c['reasons'] for c in checks)
        and all(re.search(limits,c['span'],re.I) for c in checks)
        and not (correction(original_question or question) or correction(question))
        and overlap(terms(question),terms(' '.join(c['span'] for c in checks)))>0)
    missing = uncovered_subquestions(question, answer, original_question) if claims else []
    if missing:
        reasons.append('request_topic_unmatched')
    if grounded_limitation and not missing:
        reasons=[r for r in reasons if r not in ('local_insufficient','local_partial','requested_quantity_missing')]
    certificate=None
    if reasons and raw and not (correction(original_question or question) or correction(question)):
        from .local_certificates import closed_sum, explicit_subject, supported_parts
        if closed_sum(question,raw,by_id) and not set(reasons)&{'subject_role_mismatch','condition_connective_changed','ordinal_or_event_binding_mismatch','comparison_entities_reversed',
                'request_topic_unmatched','unsupported_universal','polarity_mismatch','arithmetic_not_verified'}:certificate='two_bound_source_amounts_exact_sum'
        elif set(reasons)=={'weak_claim_span'} and explicit_subject(question,raw,by_id):
            certificate='subject_from_adjacent_sentence'
        elif (set(reasons)<= {'weak_claim_span','polarity_mismatch','direction_or_comparison_unverified'}
              and supported_parts(question,raw,by_id)):
            certificate='distinct_verbatim_source_clauses'
    if certificate:reasons=[]
    # Repeating a proposition verbatim does not supply new supporting evidence.
    spans=[re.sub(r'[\s*_]+','',c['text']) for c in claims]
    if any(len(s)>=12 and spans.count(s)>=3 for s in spans):
        reasons.append('local_generation_loop')
        certificate=None
    conflict = next((note for claim in claims if (note := arithmetic_conflict(claim['text']))), None)
    if conflict:
        reasons.append('arithmetic_not_verified')
        certificate = None
    # A justified refusal for one item cannot cancel an independent risk.
    grounded_limitation = grounded_limitation and not reasons
    return {'uncovered_requests':missing,'certificate':certificate,'arithmetic_conflict':conflict,'policy':'cited_text_support_v1','review':bool(reasons),'grounded_limitation':grounded_limitation,
            'reasons':list(dict.fromkeys(reasons)),'claim_checks':checks,'request_checks':coverage}

_EXPLANATIONS=(
    (('other_source_to_check',),'其他资料中还有相关内容需要对照'),
    (('calibration_subject_mismatch',),'校准设备与提问对象不一致'),
    (('quantity_or_unit_unverified','quantity_binding_unclear','arithmetic_not_verified'),'数值、单位或计算与引文对应不清'),
    (('comparison_entities_reversed','subject_role_mismatch','direction_or_comparison_unverified'),'比较方向或对象分工需要核对'),
    (('condition_connective_changed','ordinal_or_event_binding_mismatch'),'条件组合或顺序与引文对应不清'),
    (('polarity_mismatch','unsupported_universal'),'肯定、否定或适用范围需要核对'),
    (('source_condition_missing','draft_condition_unverified'),'适用条件需要核对'),
    (('request_topic_unmatched','requested_quantity_missing'),'有小问缺少对应的原文或答案'),
    (('explicit_correction',),'本轮要求核对原文'),
    (('weak_claim_span','no_cited_text'),'有陈述与引文对应不清'),
    (('local_partial','local_insufficient','local_clarify','local_unavailable'),'本地回答未能完整解决问题'),
)
def explain_support(audit):
    matched=set(audit.get('reasons',[]))
    return '，'.join([text for codes,text in _EXPLANATIONS if matched.intersection(codes)][:2])

