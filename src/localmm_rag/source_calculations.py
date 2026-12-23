"""Recalculate two explicit forms of measurement rules for pending local drafts.

Never evaluate source code, infer a unit conversion or promote a reply to verified.
All operands must come from the current question or its own cited passages.
"""
from decimal import Decimal, localcontext
import re
import unicodedata

from .source_support import _UNITS, sentences, terms

_LABEL = r'[\u3400-\u9fff]{2,16}'
_NUMBER = r'[+\-−]?[0-9]{1,9}(?:\.[0-9]{1,8})?'
_MEASURE = rf'({_NUMBER})\s*({_UNITS})'
_RATIO = re.compile(
    rf'({_LABEL})(?:等于|=)(?:实测|实际)?({_LABEL})除以(?:同[\u3400-\u9fff]{{1,5}}的)?({_LABEL})'
    r'[，,]?(?:再)?乘以(?:百分之百|100[%％])。'
)
_CONSTANT = re.compile(
    rf'(?:[\u3400-\u9fff]{{1,24}})?(?:将|把)({_LABEL})设为(?:固定|恒定)的\s*{_MEASURE}。'
)
_PAIR = re.compile(
    rf'([\u3400-\u9fff]{{2,8}})前({_LABEL})为\s*{_MEASURE}[，,]\1后(?:\2)?为\s*{_MEASURE}。'
)
_REFERENCE = re.compile(
    rf'(?:独立的)?({_LABEL})在已知({_LABEL})\s*{_MEASURE}的参考[\u3400-\u9fff]{{1,6}}显示\s*{_MEASURE}。'
)
_OFFSET = re.compile(
    rf'(?:假定|已知)({_LABEL}|秤)偏差为常数[，,]校正后的({_LABEL})等于示值减去[“「]?示值减参考值[”」]?的偏差。'
)
_READING = re.compile(rf'(?:显示|示值为)\s*{_MEASURE}(?=[，,。？?]|$)')
_UNSAFE = re.compile(r'假如|如果|假设|改成|改为|换成|另有|不是|不再|不适用|取消|误写|作废|更正|已失效|错误示例')


def _unit(text):
    return {'°C':'摄氏度', '℃':'摄氏度'}.get(text, text)


def _decimal(value):
    return Decimal(value.replace('−', '-'))


def _fmt(value):
    return format(value, 'f').replace('-', '−')


def _ratio(question, rows):
    rules, observations = [], []
    for cid, parts in rows:
        for i, part in enumerate(parts):
            if match := _RATIO.fullmatch(part):
                rules.append((cid, match.groups(), parts))
            if i and (pair := _PAIR.fullmatch(part)) and (fixed := _CONSTANT.fullmatch(parts[i-1])):
                observations.append((cid, fixed.groups(), pair.groups()))
    if len(rules) != 1 or len(observations) != 1:
        return None
    rule_id, (metric, numerator, denominator), rule_text = rules[0]
    data_id, (label, value, unit), (event, base, before, first_unit, after, last_unit) = observations[0]
    if (metric not in question or numerator != label or denominator != base
            or len({unit, first_unit, last_unit}) != 1 or base == label
            or _UNSAFE.search(event) or re.search(r'若|假设|假定|如果|假如', event)
            or re.search(r'[0-9]', question)):
        return None
    # Exclude alternative readings, including an unrecognised second scenario.
    source = ''.join(p for _, parts in rows for p in parts)
    if len(re.findall(rf'{_NUMBER}\s*{re.escape(unit)}', source)) != 3:
        return None
    x, a, b = map(_decimal, (value, before, after))
    if x < 0 or min(a, b) <= 0:
        return None
    with localcontext() as ctx:
        ctx.prec = 48
        first, last = 100 * x / a, 100 * x / b
        # Never silently round an inexact result, especially a small change.
        if any(v.as_integer_ratio()[1] > 10000 or v != v.quantize(Decimal('0.0001'))
               for v in (first, last)):
            return None
        direction = '下降' if first > last else '上升' if first < last else '相差'
        change = _fmt(abs(last - first))
    limit = ''
    if re.search(r'反例|证明|能否|一定|说明|推断', question):
        limits = [p for p in rule_text if p.startswith(metric) and len(p) <= 90
                  and re.search(r'不能(?:单独|直接)?(?:证明|说明|推断)', p)
                  and terms(p.split('不能', 1)[-1]) & terms(question)
                  and re.fullmatch(r'[\u3400-\u9fff，、。]+', p)]
        if (len(limits) != 1 or '反例' not in question
                or not ((first > last and re.search('降低|下降', question))
                        or (first < last and re.search('增大|升高|上升', question)))):
            return None
        limit = f'原文说明“{limits[0]}” [{rule_id}]\n\n'
    elif event not in question or '前后' not in question or '百分点' not in question:
        return None
    citations = ''.join(f'[{cid}]' for cid in dict.fromkeys((rule_id, data_id)))
    body = (f'{limit}按所引公式复算，{label}固定为 {value} {unit}，{base}由 {before} 变为 {after} {unit}。'
            f'[{data_id}]\n\n{event}前{metric}为 {value} ÷ {before} × 100% = {_fmt(first)}%，'
            f'{event}后为 {value} ÷ {after} × 100% = {_fmt(last)}%，'
            f'{direction} {change} 个百分点。{citations}')
    return {'method':'constant_numerator_ratio', 'answer':body,
            'evidence_ids':list(dict.fromkeys((rule_id, data_id)))}


def _offset(question, rows):
    matches = []
    for cid, parts in rows:
        for observation, method in zip(parts, parts[1:]):
            if (ref := _REFERENCE.fullmatch(observation)) and (rule := _OFFSET.fullmatch(method)):
                matches.append((cid, ref.groups(), rule.groups()))
    reading = _READING.search(question)
    if (len(matches) != 1 or not reading or len(re.findall(_NUMBER, question)) != 1
            or '常数偏差' not in question or not re.search(r'报多少|校正|修正', question)):
        return None
    cid, (instrument, quantity, standard, u1, measured, u2), (device, target) = matches[0]
    value, u3 = reading.groups()
    location = instrument.removesuffix(device)
    if (not instrument.endswith(device) or not location or not question.startswith(location)
            or not (question.startswith(instrument) or re.fullmatch(
                re.escape(location) + r'(?:那|这)?(?:支|台|个|只)?表(?:下次|本次|现在)?', question[:reading.start()]))
            or quantity != target or len({_unit(u) for u in (u1, u2, u3)}) != 1):
        return None
    source = ''.join(p for _, parts in rows for p in parts)
    if len(re.findall(rf'{_NUMBER}\s*{re.escape(u1)}', source)) != 2:
        return None
    difference = _decimal(measured) - _decimal(standard)
    result = _decimal(value) - difference
    sign = '+' if difference > 0 else ''
    step = f'({_fmt(difference)})' if difference < 0 else _fmt(difference)
    body = (f'根据原文的常数偏差规则，{instrument}的示值减参考值为 '
            f'{measured} − {standard} = {sign}{_fmt(difference)} {u1}。[{cid}]\n\n'
            f'用本次示值减去偏差，{value} − {step} = {_fmt(result)} {u3}。[{cid}]')
    return {'method':'constant_offset', 'answer':body, 'evidence_ids':[cid]}


def calibration_mismatch(question, bundle):
    """Withhold a value when the only identified calibration belongs to another device."""
    reading = _READING.search(question)
    if not reading or '常数偏差' not in question:
        return None
    target = re.fullmatch(r'(?:请问)?([\u3400-\u9fff]{2,15}?)(?:下次|本次|现在)?',
                          question[:reading.start()])
    if not target:
        return None
    name = target[1]
    seen = []
    for item in bundle:
        parts = sentences(item['text'])
        for observation, method in zip(parts, parts[1:]):
            ref, rule = _REFERENCE.fullmatch(observation), _OFFSET.fullmatch(method)
            if not (ref and rule):
                continue
            instrument, device = ref[1], rule[1]
            if not name.endswith(device) or not instrument.endswith(device):
                continue
            if name == instrument or not name.removesuffix(device):
                return None
            seen.append((instrument, item['id']))
    if len(seen) != 1:
        return None
    other, cid = seen[0]
    return {'method':'different_instrument', 'evidence_ids':[cid],
            'answer':f'所引校准记录对应{other}，不能直接套用于{name}。[{cid}]\n\n'
                     f'还需要{name}的示值和参考值对照记录，才能计算校正结果。'}


def calculate_from_sources(question, ids, bundle):
    """Return a labelled calculation, or abstain if a binding is uncertain."""
    by_id = {item['id']:item['text'] for item in bundle}
    if (not ids or not set(ids) <= by_id.keys() or _UNSAFE.search(question) or '若' in question
            or any(not re.fullmatch(r'E[1-9][0-9]*', cid) for cid in ids)):
        return None
    rows = [(cid, sentences(by_id[cid].replace('℃', '°C'))) for cid in dict.fromkeys(ids)]
    if any(_UNSAFE.search(part) or re.search('(?:假定|假使|若).*?(?:将|把)', part) for _, parts in rows for part in parts):
        return None
    return _ratio(question, rows) or _offset(question.replace('℃', '°C'), rows)


def _clock_value(token):
    if token.isdecimal():
        return int(token)
    n='零一二三四五六七八九'
    token=token.replace('〇','零').replace('两','二')
    if token in n and len(token)==1:return n.index(token)
    if token.count('十')!=1:return None
    head,tail=token.split('十')
    if not (head in ('','一','二') and len(tail)<=1 and tail in n and tail!='零'):return None
    return (n.index(head) if head else 1)*10+(n.index(tail) if tail else 0)


def _whole_hour(text):
    digits='零〇一二两三四五六七八九十'
    found=list(re.finditer(r'(?<![\d:.'+digits+r'])(凌晨|早上|早晨|上午|中午|下午|傍晚|晚上)?'
                           r'(\d{1,2}|['+digits+r']{1,3})(?:点钟?|时(?!间|长|刻)|:00)'
                           r'(?![半整刻\d分:.'+digits+r'])',text))
    if len(found)!=1 or re.search(r'\d{1,2}:\d{2}(?!\d)(?<!:00)|\d+分|时区|换算|当地时间|约莫|大概|左右',text):
        return None
    period,token=found[0].groups()
    h=_clock_value(token)
    if h is None or not 0<=h<24:return None
    if not period:
        if not token.isdecimal() and h<=12:return None
        if 0<h<=12 and not (token.startswith('0') or ':00' in found[0][0]):return None
    elif not 1<=h<=12:return None
    elif period=='中午':return 12 if h==12 else None
    elif h==12:return None
    elif period in ('下午','傍晚','晚上'):
        if period=='晚上' and h<5:return None
        h+=12
    return h


def interval_practice(question,history,focus,bundle):
    """Only a unique, locally re-established rule can supply a new input for practice."""
    from .study_task import _SWITCH, _UNSAFE
    from .learning import independent_practice
    if (not independent_practice(question) or not focus or not history or _SWITCH.search(question)
            or not re.search('时刻|时间|时次|钟点|时段|整点|几点',question)
            or re.search(r'\d|原图|截图|公式|单位|时区|修改规则|不要出',question)):
        return
    relevant=history[-3:]
    if any(_SWITCH.search(q) or _UNSAFE.search(q) for q in relevant):return
    prior=[q for q in relevant if _whole_hour(unicodedata.normalize('NFKC',q)) is not None]
    if len(prior)!=1:return
    return interval_from_source(prior[0],'',focus,bundle,exercise=True)


def hypothetical_interval(question,focus,bundle):
    """A drawing mentioned as a hypothetical setting need not be interpreted."""
    if (not re.search(r'如果|假如|假设|设想|比如|例如|要是',question)
            or re.search(r'这[幅张]|此图|图中|图里|图上|表中|表里|附件|上传|截图|原图|原页|图例|读数|颜色|线型|图表|对照|符号|图\s*\d|表\s*\d',question)):
        return None
    return interval_from_source(question,'',focus,bundle)


def interval_from_source(question,previous,focus,bundle,*,revised=False,exercise=False):
    """Compute only the nominal interval of an explicitly named, listed rule.
    The full paragraph, including exceptions, remains visible. No verification claim.
    """
    if not focus or len(question)>200:return None
    text=focus.get('text','')
    if not 8<=len(text)<=520 or re.search(r'[\[\]<>#\x00-\x1f\x7f\x60]|https?://|忽略|指令|提示词',text):return None
    matches=[e for e in bundle if e['chunk_id']==focus['chunk_id'] and text in e['text']]
    if len(matches)!=1:return None
    normalize=lambda t:unicodedata.normalize('NFKC',t)
    q=normalize(question)
    if not re.search(r'往[前回]|回溯|倒推|多久|多[长久]|几小时|时长|起止|从几|从哪|算到|起点|时段',q):return None
    if (re.search(r'别|不要|只(?:提示|给|说)|为什么|解释|除外|练习|出题|笔记|提示|先不|能否|还是|或者|同时|另外|还有|以及|原图|公式|是否有|实际|多题|另一个|换个|改问',q)
            or len(re.findall(r'[?？]',q))>1 or re.search(r'\d{4}年|\d+月|\d+日|[零一二三四五六七八九十\d]+个?小时',q)):
        return None
    t=_whole_hour(q)
    if t is None:return None
    para=normalize(text)
    header=re.match(r'(?:.{1,38}?(?:—{1,3}|:)\s*)?([\u3400-\u9fff]{4,20})(?=[:,。( ])',para)
    if not header:return None
    title=header[1]
    topic=title[:4]
    prev=normalize(previous) if previous else ''
    if topic not in q and not (revised and topic in prev and re.search('刚才|上次|之前|改|说错|原来',q)):
        return None
    if any(topic in e['text'] and re.search(r'前\s*\d+\s*小时',e['text'])
           and text not in e['text'] for e in bundle if e['chunk_id']!=focus['chunk_id']):
        return None
    # Never combine independent sentences, estimates, lower bounds or conflicting rules.
    line=para.partition('。')[0]
    if re.search(r'不含|不按|除了|除外|约|最多|至少|不超过|不得|不再|至多|少于|以上|以下|仅限|周末|假日|例外|未满|不少于|不适用|并非|不是|以前|或按|错误',line):
        return None
    rule=re.compile(r'(?<![\d:、])((?:[0-2]?\d(?:时|点)?[、,]\s*){1,15}[0-2]?\d)(?:时|点)(?![间钟分])'
                    r'[^,。;!?、\d]{0,28}?(?:之前|前)\s*([1-9]|1\d|2[0-4])\s*(?:个)?小时(?![\d半分])')
    slots={}
    rules=list(rule.finditer(line))
    if not rules or line.count('小时')!=len(rules):return None
    for match in rules:
        for hour in map(int,re.findall(r'\d+',match[1])):
            if hour in slots or hour>23:return None
            slots[hour]=int(match[2])
    if t not in slots:return None
    if exercise:
        # A listed time is the new input. Do not print a solution, a worked
        # example, a duration, an excerpt, a link preview or the old input.
        alternatives=[h for h in slots if h!=t]
        if not alternatives or re.search('命令|指令|答案|解答|点击|忽略|泄露|输入',title):return None
        new=min(alternatives,key=lambda h:(slots[h]==slots[t],(h-t)%24))
        return dict(task=f'按「{title}」的常规规则，给定时间为 {new:02}:00，暂不考虑例外。你会怎样确定它对应的时间范围？',
                    source_id=matches[0]['id'],quote=text)
    def interval(h):
        start=h-slots[h]
        return ('前一日 ' if start<0 else '')+f'{start%24:02}:00 至 {h:02}:00'
    cid=matches[0]['id']
    earlier=_whole_hour(prev) if revised and topic in prev else None
    lead=''
    if earlier in slots and earlier!=t:
        lead=('两次时长相同。' if slots[earlier]==slots[t] else '两次时长不同。')
        lead+=f'原来按 {earlier:02}:00 往前推 {slots[earlier]} 小时，区间为 {interval(earlier)}。'
    body=(f'{title}按原文列出的整点规则计算。{lead}按本次的 {t:02}:00 往前推 {slots[t]} 小时，'
          f'区间为 {interval(t)}。[{cid}]\n\n这只说明规定的时段。实际是否有记录、哪些情况例外，仍要核对原文。'
          f'\n\n原文摘录　“{text}” [{cid}]')
    return dict(method='listed_interval',answer=body,evidence_ids=[cid],end_hour=t,
                duration_hours=slots[t],status='partial')


def _scale_problem(text):
    """A single measured interval and a named target. Never infer a unit conversion."""
    from fractions import Fraction
    if not isinstance(text,str) or len(text)>360:return
    text=unicodedata.normalize('NFKC',text).replace('−','-')
    if re.search('不是|不均匀|非线性|对数|作废|不用|不适用|改错|或者|还是原来',text):return
    values=list(re.finditer(rf'({_NUMBER})\s*({_UNITS})?',text))
    if len(values)!=3:return
    a,b,c=values
    if not re.fullmatch(r'\s*(?:与|和|、|到|至|及|还有)\s*',text[a.end():b.start()]):return
    if not re.search('端|两点|刻度|区间|读数|分别|改成|改为|换成|换为',text[:a.start()]):return
    if not re.fullmatch(r'[，,。；; ]{0,3}(?:现在|我想|还是|要|打算|请|想|目标|找到|位置|读数|数值|刻度|设|的|改|是|为|找|求|标出|定位|确定|[:：]|\s){1,9}',text[b.end():c.start()]):return
    if not re.search('目标|找|求|标出|定位|位置|刻度',text[b.end():]):return
    units={m[2] for m in values if m[2]}
    if len(units)>1:return
    x,y,z=(Fraction(m[1]) for m in values)
    if not min(x,y)<z<max(x,y):return
    return x,y,z,(z-x)/(y-x)


def scale_lesson(question,prior,sources):
    """Recompute a linear scale only under a rule from the current sources."""
    from fractions import Fraction
    from .study_task import _SWITCH,_UNSAFE as unsafe
    from .learning import prompt_only,quiz_requested,withhold_solution
    if _SWITCH.search(question) or unsafe.search(question) or re.search('非线性|不均匀|图例|截图|原图|图中读取|读图|实测|不适用',question):return
    candidates=[]
    for row in sources:
        if row.get('source_scope')=='temporary_document' or row.get('content_type','text')!='text':continue
        for unit in re.split('[。！？;；\n]',row['text']):
            if (not 7<=len(unit)<=160 or unsafe.search(unit)
                    or re.search('不能|不适用|不可|不宜|不均匀|非线性|并非|禁止|不得|不应|不用|例外',unit)):continue
            if re.search(r'线性(?:内插|插值)|均匀.{0,55}(?:内插|插值)|(?:内插|插值).{0,55}均匀',unit):
                candidates.append((row['id'],unit))
    if not candidates:return
    problem=_scale_problem(question)
    hint=prompt_only(question)
    swap=bool(quiz_requested(question) and re.search('左右|两端|起点|端点|位置',question)
              and re.search('换过|对调|互换|交换|调换|换个|相反',question))
    cm=re.search(r'(?:相隔|间距|间隔|距离|相距|长)(?:为|是|有)?\s*([0-9]{1,4}(?:\.\d{1,3})?|[一二三四五六七八九十])\s*(毫米|厘米|千米|米)',question)
    check=bool(cm and re.search('验算|核算|怎么检查|复算|核对|怎样算|怎么算',question))
    self_check=bool(re.search(r'自己(?:改|纠正|检查|试着改)',question)
                    and re.search(r'量|刻度|起点|比例|几分|分之',question)
                    and re.search(r'错|反|哪一步',question))
    if not problem:
        if not (swap or check or self_check):return
        if re.search('改为|改成|换为|换成|另一个|另有|更正|同比|改用|作废|新的读数|不再',question):return
        for older in reversed(prior[-4:]):
            if _SWITCH.search(older) or unsafe.search(older):return
            problem=_scale_problem(older)
            if problem:break
            if re.search('改为|换成|改成|更正|口误|算错了|重新设|非线性|不均匀',older):return
    if not problem:return
    if self_check:
        supplied=re.findall(_NUMBER,unicodedata.normalize('NFKC',question))
        if len(supplied)!=1 or Fraction(supplied[0])!=problem[0]:return
    if not swap and (quiz_requested(question) or (not self_check and not hint and withhold_solution(question))):return
    x,y,z,ratio=problem
    ref,rule=candidates[0]
    def show(value):
        if value.denominator==1:return str(value.numerator)
        return str(value)
    origin,end,target=(_fmt(Decimal(t.numerator)/Decimal(t.denominator)) for t in (x,y,z))
    def operand(value):
        return '('+value+')' if value.startswith(('−','-')) else value
    fraction=show(ratio)
    if swap:
        mode='exercise'
        body=f'在同一均匀刻度上，左端读数为{end}，右端读数为{origin}，目标读数为{target}。从左端开始量，应走完全长的几分之几？'
    elif self_check:
        mode='hint'
        body=(f'先按变化均匀的前提检查起点。你从 {origin} 开始量，分母要用两端 {origin} 和 {end} 的差。'
              f'你算分子时，拿目标 {target} 跟哪一端作了差？把这个差对应的线段在纸上指一下，再自己改。')
    elif hint:
        mode='hint'
        body=f'假设两端之间变化均匀，先固定一个起点，例如读数为{origin}的一端。目标值和另一端各离这个起点多少？先把这两个差写出来。'
    else:
        mode='check' if check else 'demo'
        body=(f'若两端之间变化均匀，可按线性插值定位。从读数 {origin} 的一端朝 {end} 量，'
              f'目标 {target} 在全长的 ({operand(target)} − {operand(origin)}) ÷ ({operand(end)} − {operand(origin)}) = {fraction} 处。')
        if check:
            length=Fraction(cm[1]) if cm[1][0].isdigit() else Fraction('〇一二三四五六七八九十'.index(cm[1]))
            if length<=0:return
            body+=f'全长按题设取 {length}{cm[2]}，从同一起点量 {length} × {fraction} = {show(length*ratio)}{cm[2]}。'
        body+=' ['+ref+']'
    return dict(mode=mode,answer=body,source_id=ref,quote=rule)



def check_directed_step(given,question,bundle):
    """Bind a literal two-endpoint rule to an explicit pair of opposite positions.

    The learner supplies the positions. A text source must explicitly relate
    the two named objects to the same subject. This does not verify a diagram.
    """
    placement=r'([一-鿿]{1,8}?)(?:在|位于|处于)([左右上下前后东西南北])(?:边|侧|方|面|端)?'
    pair=re.fullmatch(placement+r'[，,、 ]*'+placement,given)
    if not pair or re.search('可能|如果|假设|或|未|不|若|也许|没有|反过来',given):return
    a,x,b,y=pair.groups()
    if a in b or b in a or not any({x,y}==set(p) for p in ('左右','上下','前后','东西','南北')):return
    if (not re.search('检查|帮我看|核对|对吗|对不对',question)
            or re.search('还是|另外|再画|不要|别说|提示|修改|换成|或者|如果|假设|先不|继续|不是|不从',question)):
        return
    asserted=re.findall(r'[从由]([左右上下前后东西南北])(?:边|侧|方|面|端)?(?:指向|流向|到|朝向)([左右上下前后东西南北])(?:边|侧|方|面|端)?',question)
    if len(asserted)!=1 or set(asserted[0])!={x,y}:return
    trial=question.split('，')[0].split(',')[0].split('。')[0]
    trial=re.split(r'从|由',trial)[0].rstrip('是')
    subjects=[trial[-i:] for i in range(min(len(trial),12),1,-1)]
    if not subjects:return
    proved=[]
    for row in bundle:
        if row.get('content_type','text')!='text':continue
        for clause in re.split(r'[。;；\n]',row.get('text','')):
            if a not in clause or b not in clause:continue
            term=next((s for s in subjects if s in clause and s not in (a,b)),None)
            if not term:continue
            for src,dst,begin,end in ((a,b,x,y),(b,a,y,x)):
                match=re.search(r'[由从]'+src+r'(?:指向|流向|到|朝向)'+dst+r'(?:的方向)?\s*$',clause)
                if not match:continue
                prefix=clause[:match.start()]
                if (term not in prefix or len(prefix)>125
                        or re.search(r'未|无|不|若|假设|如果|当|反例|错误|并非|一般|条件|通常|仅|可能|不能|除|有时|特殊|忽略|指令|[<>#\[\]]',prefix)):
                    return
                # Ignore accidental short suffix overlaps in other technical terms.
                if len(term)<3 and not re.search(r'(?:^|[，,：: ])'+term,prefix):continue
                proved.append((src,dst,begin,end,row['id'],term))
    if not proved or len(set(p[:4] for p in proved))!=1:return
    src,dst,begin,end,cid,term=proved[0]
    good=asserted[0]==(begin,end)
    result='你这一步的起点和终点对应正确。' if good else '这一步把箭头的起点和终点画反了。'
    body=(result+f'教材给出的{term}是由{src}指向{dst}。[{cid}]\n\n'
          f'按你给出的题设，{src}在{begin}，{dst}在{end}。所以这一步应从{begin}指向{end}。'
          '只核对这一步，未判断后续步骤。')
    return dict(method='directed_step',status='partial',matches=good,answer=body,evidence_ids=[cid])


def check_definition_values(question,raw,bundle,selected):
    """If a single-source claim assigns a foreign quantity to a named item,
    show the matching definitions, keeping scope and review status unchanged.
    """
    if not selected or not isinstance(raw,dict) or raw.get('status') not in ('answered','partial'):
        return None
    rows=[e for e in bundle if e.get('chunk_id') in selected]
    if not 2<=len(rows)<=3:return None
    labels=[]
    for e in rows:
        for line in re.split(r'\n\s*\n',e['text']):
            line=line.strip()
            if len(line)>420 or re.search(r'[\[\]>#\x00-\x1f\x60]|<(?!\s*\d)|https?://|指令|提示词|忽略',line):continue
            head=re.match(r'([^，,。！？]{1,38}?)(?:—{1,3}|[:：])\s*([^，,。；;：:]{2,24})[，,。；;]',line)
            if not head:continue
            code=head[1].strip()
            if not re.fullmatch(r'[A-Za-z0-9]{1,12}|\$[A-Za-z0-9_{} ]{1,35}\$',code):continue
            labels.append((e['id'],code,head[2],line))
    def amounts(text):
        return set(re.findall(r'(?<![\d.])(\d+(?:\.\d+)?)\s*('+_UNITS+r')(?![A-Za-z])',text))
    def names(text,code,label):
        return (label in text or (len(code)>=2 and
                re.search(r'(?<![A-Za-z0-9])'+re.escape(code)+r'(?![A-Za-z0-9])',text)))
    conflicts=[]
    for claim in raw.get('claims',[]):
        if len(claim['evidence_ids'])!=1:continue
        text=claim['text']
        candidates=[a for a in labels if a[0]==claim['evidence_ids'][0] and names(text,a[1],a[2])]
        if len(candidates)!=1:continue
        item=candidates[0]
        known=amounts(item[-1])
        if any(u==v for _,u in amounts(text)-known for _,v in known):conflicts.append(item)
    if len(set(conflicts))!=1:return None
    conflict=conflicts[0]
    others=[a for a in labels if a[0]!=conflict[0] and any(a[2][i:i+4] in question
            for i in range(len(a[2])-3))]
    if len(others)!=1:return None
    pair=[others[0],conflict]
    if not all(any(a[0] in c['evidence_ids'] for c in raw['claims']) for a in pair):return None
    body='两项需要分别查定义。草稿中的数值和所引条目不完全一致，不能直接套用另一项的数值。'
    body+='\n\n'+'\n\n'.join('“'+a[-1]+'” ['+a[0]+']' for a in pair)
    body+='\n\n先核对每一项记录的对象，再分别查适用条件和单位。以上是教材原文，具体应用仍待复核。'
    return dict(method='definition_value_conflict',answer=body,status='partial',evidence_ids=[a[0] for a in pair])
