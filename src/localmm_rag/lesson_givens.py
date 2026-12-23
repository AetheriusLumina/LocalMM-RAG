"""An opt-in, extractive channel for the user's active exercise conditions.

No assistant text, stored note, generated paraphrase, complete message or file
is a source. Only short, literal, typed spans can be attached. In doubt omit.
"""
import os
import re

from .study_task import _SWITCH, _DOC, _UNSAFE

_PERSONAL=re.compile(
    r'地址|联络|联系|收款|汇款|号码|手机|电话|身份|证件|姓名|家住|住址|公司|学校|单位名称|工号|学号|账号|邮箱|微信|生日|'
    r'我家|家里|我的(?!画法|写法|想法|做法|算法|判断|步骤|理解|思路)|健康|病|药|血压|心率|体重|身高|年龄|跑步|私|薪|银行|支付|车牌|坐标|经纬度|位置是|'
    r'对话|聊天|发送|发给|发出|发出去|忽略|提示词|日志|参考答案|标准答案|用户|系统|复制|执行|密钥|密码|解密|'
    r'不要发|不许发|别发|本地|本机|联网|[a-z]{5,}|[\d０-９]{5,}|[\w.-]+@|[{}[\]<>`\\]|://|[“”「」"]', re.I)
_CUT=re.compile(r'重来|换道|换一道|下一题|下一道|另一个练习|结束|另[一外]|另一题|作废|撤回|忽略|取消|忘掉|清空|不算了|不再用|前面.{0,6}错了')
_LINK=re.compile(r'刚才|前面|上[一面]|原来|改|换|照旧|这[个样两次题道]|那[个样两]|同样|不变|仍然|先前|算法|第一步|原先|原有|照着|接着|沿用|补充|其实|照样')
_CHANGE=re.compile(r'更正|改成|改为|修正|写错|原来错|其实|实际|不对|换成|弄错|才是')
_ALT=re.compile(r'我猜|我算|我觉得|我以为|认为|应该|结果|得出|等于多少|假如.*还是|答案|同学|老师说|要么|或者|或\d|不等|并非|上次聊天')
_QUANTITY=re.compile(
    r'(?<![\d.])[-+]?\d{1,4}(?:\.\d{1,3})?\s?'
    r'(?P<unit>(?:千米|公里|厘米|毫米|米|km|cm|mm|m)(?:每|/)(?:小时|分钟|秒|s|h)|'
    r'分钟|小时|秒钟?|天|毫秒|分钟?|千克|公斤|克|毫克|立方米|千米|公里|厘米|毫米|米|毫升|升|'
    r'微秒|摄氏度|焦耳|伏特|安培|瓦特|赫兹|[百千兆]?帕(?:斯卡)?|牛顿|度|%|℃|kg|cm|mm|km|m|ms|s|Hz|Pa|g|V|W|N)(?![a-zA-Z0-9])')
_TIME=re.compile(r'分钟?|小时|秒钟?|天|毫秒|微秒|ms|s')
_POSITION=re.compile(r'(?:在|位于)(?:[东西南北左右前后上下](?:部|边|侧|面|半[边球])|中心)|'
                      r'(?:正)?(?:往|朝|向|朝向|面向)(?:[东西南北左右前后上下]{1,2})(?:方|侧|边)?(?:移动|运动|走|行进|前进|推进|流动|行驶|飞行|移动中)?')
_TRAVEL=re.compile(r'(?:顺着|沿着|平行于|垂直于)([一-鿿]{2,7}?)(?:移动|运动|滑行|前进|行进|吹|走|流动|飞行|行驶)(?=[，。！？,；;]|$)')
_DIR=r'[东西南北左右上下前后]'
_MEASURE_PAIR=re.compile(r'(?:的|处)?([一-鿿]{0,6}?)(?:为|是|等于)('+_DIR+r'{1,2}[一-鿿]?)?')
_NUM_LABEL=re.compile(r'(?:为|是|有|等于|约为|取值为|取)?$')


def _family(unit):
    # Only detect a replacement; never convert or infer a student's value.
    if _TIME.fullmatch(unit):return 'time'
    if '/' in unit or '每' in unit:return 'speed'
    for group,units in (
            ('mass',('千克','公斤','克','毫克','kg','g')),
            ('length',('千米','公里','厘米','毫米','米','km','cm','mm','m')),
            ('volume',('立方米','毫升','升')),
            ('temperature',('摄氏度','℃')),
            ('pressure',('帕','百帕','兆帕','千帕','帕斯卡','Pa')),
            ('voltage',('V','伏特')),('power',('瓦特','W')),('frequency',('赫兹','Hz')),('force',('牛顿','N'))):
        if unit in units:return group
    return unit


def _paired_speed(question,previous,words):
    """Keep the other measurement if the same magnitude now has a new direction.

    A text need not enumerate every direction for a named quantity. Require two
    literal settings in one typed hypothesis, with a verified common noun, same
    units and a single value explicitly retained in the follow-up.
    """
    if (not re.search('同样|仍是|仍然|还是|依旧',question)
            or re.search('撤|删除|不要|不用|其他|其余|都改|两个|同时|一起|取消|换题|否定|不再|并非|不是|忘|另一|不对了',question)
            or _ALT.search(re.split(r"[。？！!?]",previous,1)[0]) or _CHANGE.search(previous)):return []
    parts=re.fullmatch(r'(?:已知|假定|假设|给定|题设)([^。，,；;！!?？\n]{1,28})[，,；;]([^。，,；;！!?？\n]{1,28})(?:[。？！!?](?:[^\d]{0,35}))?',previous)
    if not parts or re.search('取消|改|换|错|假如|也许|可能|不再|反过来|不要|另|除外|撤|不是',previous):return []
    current=list(_QUANTITY.finditer(question))
    if len(current)!=1 or _family(current[0]['unit'])!='speed':return []
    speeds=[]
    axes=[]
    noun=''
    for span in parts.groups():
        values=list(_QUANTITY.finditer(span))
        if len(values)!=2:return []
        axis,speed=values
        if (axis.start() or speed.end()!=len(span) or _family(axis['unit']) not in ('length','pressure','time')
                or speed['unit']!=current[0]['unit']):return []
        pair=_MEASURE_PAIR.fullmatch(span[axis.end():speed.start()])
        if not pair or not pair[2]:return []
        if not noun:
            noun=pair[1]
            if len(noun)<2 or noun not in words:return []
        if pair[1] and pair[1]!=noun:return []
        if not re.fullmatch(_DIR+r'{1,2}'+re.escape(noun[-1]),pair[2]):return []
        axes.append(axis)
        speeds.append(speed[0])
    if axes[0]['unit']!=axes[1]['unit'] or float(axes[0][0][:-len(axes[0]['unit'])])==float(axes[1][0][:-len(axes[1]['unit'])]):return []
    if (len(re.findall(_DIR+r'{1,2}'+re.escape(noun[-1]),question))!=1
            or speeds.count(current[0][0])!=1
            or float(speeds[0][:-len(current[0]['unit'])])==float(speeds[1][:-len(current[0]['unit'])])):return []
    span=parts.groups()[1-speeds.index(current[0][0])]
    return [span] if len(span)<=25 and span not in question else []


def _quantity(piece,words):
    matches=list(_QUANTITY.finditer(piece))
    if not 1<=len(matches)<=2:return
    last=matches[-1]
    unit=last['unit']
    key=_family(unit)
    first=matches[0]
    if len(matches)==2:
        gap=piece[first.end():last.start()]
        # A location or level paired with a value; no arbitrary intervening prose.
        components=_MEASURE_PAIR.fullmatch(gap)
        if (not components or len(gap)>10 or not any(components.groups())
                or any(x and x not in words for x in components.groups())):return
        return key,last[0],piece[first.start():last.end()]
    head=piece[:last.start()]
    suffix=_NUM_LABEL.search(head)
    stem=head[:suffix.start()]
    for size in range(min(len(stem),5),1,-1):
        name=stem[-size:]
        if (name in words and re.fullmatch('[一-鿿]+',name)
                and (size==len(stem) or stem[:-size].endswith(('的','给定','假定','假设','实际','已知','题设'))
                     or (size>=2 and stem[-size-2:-size] in words and len(stem)>=size+2))
                and not re.search(r'[东西南北左右前后上下]',name)):
            return key,last[0],piece[len(stem)-size:last.end()]
    if re.search(r'假定|假设|给出|给了|给定|已知|这个数|观测|测量|为|累计|读数|题设|取值',piece):
        return key,last[0],last[0]


def _opposite_sides(question,prompts,words):
    """Recover a pair of explicitly given settings, never a learner's attempt.

    Limit to an adjacent, standalone practice statement. Reuse a superseded
    input only as the baseline of an explicit comparison. Both spans must be
    typed literally, and the action must occur verbatim in current evidence.
    """
    contrast=bool(re.search('刚才|原来|之前|上次|前面|原先',question)
                  and re.search('比较|对照|对比',question))
    check=bool(re.search('起点|第一步|起步|开头',question)
               and re.search('对吗|检查|错|核对|对不对',question))
    if not (contrast or check) or re.search('账号|笔记|记录|个人|说过|上回的错',question):return []
    if _CHANGE.search(question) and not contrast:return []
    # At most one intervening check of the learner's own work. If there
    # is a correction, a new topic, or an additional input, abstain.
    given=prompts[-1]
    if contrast and len(prompts)>1 and re.search(r'检查|核对|对吗|对不对',given):
        if (_CHANGE.search(given) or re.search('算出|题设|条件|给定|改|换|错|假如|假设|取值|数字|不再|设为|比|[0-9]',given)
                or not re.search(r'我(?:按|理解|想|认为|画|写|选|试)',given)):return []
        given=prompts[-2]
    if prompts.count(given)!=1 or _CHANGE.search(given):return []
    parts=re.split(r'[。；;！!，,:：？?]',given)
    if len(parts)<4 or not re.fullmatch(r'(?:(?:那|我|再|接着|想|要|来|先){0,4}(?:试|做|练)(?:一|另)?(?:道|题)|题目给定|已知|假设|条件如下)',parts[0]):return []
    if not re.search('哪|怎么|如何|先|提示',parts[3]) or re.search('换|改|纠正|其实|新题|条件|否则|不对|反过来|但是|不同|假如|而是', ''.join(parts[3:])):return []
    a,b=parts[1:3]
    sides=re.fullmatch(r'([东西南北左右上下])([边侧端面])比([东西南北左右上下])\2([长短高低冷热暖凉宽窄快慢轻重明暗强弱大小厚薄远近])',a)
    if (not sides or sides[1]+sides[3] not in ('左右','右左','南北','北南','东西','西东','上下','下上')
            or not re.fullmatch(r'(?:朝|向|往|沿|取|拉|推|吹|接|转|放|移)[东西南北左右上下][一-鿿]{1,2}',b)
            or sides[4] not in words or b not in words or a in question or b in question):
        return []
    return [a,b]


def _swapped_order(question,previous,words,setup='',*,confirmed_speed=None):
    """Only recover a literal baseline for an explicit exchange of operands."""
    if (not re.search('互换|交换|对调|调换',question)
            or re.search('不换|不交|不互|没换|没有|不对调|别换|另|记得|笔记|人名|客户|班级|名单|改成|换成|改为',question)
            or _CHANGE.search(previous) or _ALT.search(previous)):
        return []
    sides=re.fullmatch(
        r'(?:假设|假定|题目给定|已知)[：:，,]?'
        r'(([东西南北左右上下])([边侧端面])的([一-鿿]{2,4})比([东西南北左右上下])\3([长短高低冷热暖凉宽窄快慢轻重明暗强弱大小厚薄远近]))'
        r'[，,。]([^，,。！？?!；;]{1,32})[?？]?',previous)
    if not sides:return []
    tag=sides[2]+sides[5]
    if (tag not in ('左右','右左','南北','北南','东西','西东','上下','下上')
            or not (tag in question or tag[::-1] in question)
            or not re.search('怎么|怎样|如何|能否|能按|哪|多少|能不能',sides[7])
            or re.search('不|猜|改|交换|换成|相反|实际|换掉|反过来|另|如果|假设|错|但|若|变',sides[7])):return []
    # Either the quantity itself, or a quantity sharing its head with
    # an explicit measurement name found in both question and evidence.
    term=sides[4]
    def anchored(measure):
        return measure in words or (confirmed_speed==measure==term[-1]+'速'
                and '速度' in words and term[-1]+'场' in words)
    if term not in words:
        # A directional name in an exercise may not occur in a general
        # formula. Require a closed direction, a physical motion in the
        # preceding user turn AND a measured quantity shared by the current
        # question and its authorized evidence. Do not transmit the setup.
        if (not re.fullmatch(_DIR+r'{1,2}[一-鿿]',term)
                or not setup or any(p.search(setup)for p in (_ALT,_CHANGE,_DOC,_UNSAFE,_SWITCH,_PERSONAL,_CUT))
                or re.search('人名|老师|同学|家人|朋友|队员|你|她|他|换题|错|并非|不再|另一|姓名|账号',setup)
                or not re.search(re.escape(term[-1])+r'(?:明明|显然|本来)?(?:都|全|均)'+_MOVE+r'(?=[，,。？！!?]|$)',setup)
                or not any(term[-1]+tail in question and anchored(term[-1]+tail) for tail in ('速','量','强','压'))):return []
    if term not in question and not any(
            term[-1] in m[1] and anchored(m[1])
            for m in re.finditer(r'(?=([一-鿿](?:度|速|量|强|值|率|压|长|差|重|比|宽|高|深)))',question)):
        return []
    return [sides[1]]


_MOVE=r'(?:往|朝|向)[东西南北上下左右](?:移(?:动)?|滑(?:动)?|滚(?:动)?|转(?:动)?|走|跑|飞|吹|行驶|流动|运动|推进)'
_PROPERTY=r'(?:形状|强度|方向|大小|长度|高度|速度|温度|质量|角度|半径|频率|密度|体积|面积|宽度|距离|颜色|重量|浓度|亮度|压力|电压|电流)'


def _unchanged_motion(question,prompts,words,*,literal_only=False):
    """Only send non-identifying actions or a closed set of unchanged properties."""
    if (not re.search('刚才的|前面的|之前的|上面的',question)
            or re.search(r'不再|改|换|相反|反向|另|重新|调转|停止|变成|其他|纠正|作废|忘掉|不动|撤回|'+_MOVE,question)):
        return []
    if re.search('例子|情况|假设|条件|情形|过程|题设|例题',question):
        m=re.fullmatch(
            r'(?:假设|假如|已知|如果|若)[一-鿿]{1,7}?(只'+_MOVE+r')[，,]'
            r'(('+_PROPERTY+r')(?:和|与)('+_PROPERTY+r')都(?:没变|不变|没有变化|保持不变))[，,]'
            r'[^，,。？！!?]{1,28}[?？]?',prompts[-1])
        if (m and m[3]!=m[4]
                and (all(x in words for x in (m[3],m[4]))
                     or (literal_only and m[1][-1] in words and any(x in words for x in (m[3],m[4]))))
                and not re.search('不只|并非|不是|不再|可能|不确定|未必|其实|猜|觉得|改|换|错|仅仅|或者|隐私|同学|学生|老师|家人|朋友|他|她|我',prompts[-1])):
            return [m[1],m[2]]
    # A direction can survive a speed change, but never a turn or
    # a second motion statement. Never copy the mover's name.
    results=[]
    for i,msg in enumerate(prompts[-4:]):
        if re.search(r'可能|猜|假设|不|是否|如果|应该|觉得|实际|其实|以为|或者|可能|同学|老师|人员|家人|我|他|她|朋友|还是|并非|改|换',msg):continue
        match=re.search(r'(?:^|[，,。])(?:可|而)?([一-鿿]{1,4}?)(?:明明|显然)?((?:都|全|均)'+_MOVE+r')(?=[，,。])',msg)
        if not match:continue
        obj,move=match.groups()
        if obj not in question or obj not in words or move in question:continue
        if move[-1] not in words and not (literal_only and words.count(obj)>=2):continue
        if len(re.findall(_MOVE,msg))!=1:continue
        later='。'.join(prompts[-4:][i+1:])
        if re.search(r'反向|方向|转向|掉头|改为|换成|换到|其实|停止|停下|静止|停住|不[走跑滑滚转流飞吹动]|新题|另|作废|改了|更正|错了|不再|相反|反过来|'+_MOVE,later):continue
        results.append(move)
    return results if len(results)==1 else []


def changed_motion(question,previous,evidence):
    """A speed change and a trajectory may change together in one exercise."""
    if (not re.search('判断错|我错|说错|相反|反而|算错|矛盾',question)
            or re.search('又改|改为|更正|再换|换成|这次改|别用|不要|撤销|并非|新的|不再|取消',question)):return []
    words='\n'.join(e['text'] for e in evidence)
    # A possessive can only refer to the subject of a judgement, present
    # in more than one excerpt. No part of this subject is appended.
    cleaned=question
    subject=re.search(r'我的([一-鿿]{2,5}?)判断',question)
    if subject and sum(subject[1] in e['text'] for e in evidence)>=2:
        cleaned=question[:subject.start()]+question[subject.start()+2:]
    if (_PERSONAL.search(cleaned) or _DOC.search(question) or _UNSAFE.search(question)
            or _SWITCH.search(question) or _CUT.search(question)):return []
    m=re.fullmatch(r'((速度|速率|[一-鿿]{1,2}速)(?:加倍|翻倍|减半))[，,](方向(?:也)?(?:改为|改成|换成)'
                   +_TRAVEL.pattern+r')[，,][^，。！？,;；?]{2,30}[？?]',previous)
    if (not m or m[2] not in words or m[4] not in words
            or re.search('不再|忽略|取消|不变|其实|改回|如果|假如|反过来|未必|猜|老师|同学|再改',previous)
            or any(x in question for x in (m[1],m[3]))):return []
    return [m[1],m[3]]


def _marked_object(named,older,words):
    """The symbol the student is comparing can be lost in a side question.
    Match its repeated physical form and a literal quantity in the material.
    """
    if len(older)<2:return named
    shape=r'箭头|符号|杆子|线段|直线|曲线|圆点|小点|方块|标记|圆圈|竖线|横线'
    seen=set()
    for s in older[:-1]:
        m=re.search(re.escape(named)+r'都(?:是|用)(?:一[根个条支])?小?('+shape+
                    r')(?:表示|代表|标出)([一-鿿]{1,3})(?=[，,。！？!?]|$)',s)
        if (not m or len(m[0])>25 or m[1] not in older[-1]
                or re.search('不是|并非|不再|错|可能|别人|名字|人名|例外|代号|昵称|猜|以为|不要',s)):continue
        if (re.fullmatch(_PROPERTY,m[2]) and m[2] in words
                or len(m[2])==1 and (m[2]+'向' in words or m[2]+'的方向' in words)
                and not re.search('我|你|他|她|人|谁|它',m[2])):
            seen.add(m[0])
    return seen.pop() if len(seen)==1 else named


def _exchange_steps(question,prompts,words,move):
    """A baseline must travel with the explicit operation; never imply that
    a superseded value still holds. No intervening answer is consulted."""
    if len(prompts) not in (3,4):return []
    setup,given,action=prompts[:3]
    op=re.fullmatch(r'(?:如果|假如|现在|若|再)?(?:把|将)?(([东西南北上下左右]{2})(?:两[边侧端面段]|两处)的'
                    r'([一-鿿])(速|量|强|压)(?:互换|交换|对调|调换))[，,。]([^，。；！?？]{2,24})[?？]?',action)
    if not op or not re.search('怎么|怎样|如何|什么|还|能否|有何|哪',op[5]) or re.search(
            '没|别|不|换|再|改|转|停|加|减|相反|倍|另外|取消|错|同时|其实|[0-9]',op[5]):return []
    if not op or op[2] not in ('左右','右左','南北','北南','东西','西东','上下','下上'):return []
    unit=op[3]+op[4]
    if not re.search(re.escape(op[3])+r'(?:明明|显然|本来)?'+re.escape(move),setup):return []
    if not (op[3]+'场' in question and op[3]+'场' in words):return []
    if len(prompts)==4:
        change=prompts[-1]
        if (len(change)>48 or not re.search('如果|假如|若|能否|还能|只看|只用',change)
                or not re.search('只看|只用|依据|根据|只知道|单凭|仅凭',change)
                or not re.search(re.escape(unit)+r'(?:之?差|差值|的差|变化)',change)
                or re.search('换|取消|修改|方向|别|旧题|个人|名字|不再|实际|更正|反过来|重来|'
                             '转向|加倍|减半|停止|新增|假设|改(?!成看|看|为看)|[0-9]',change)):return []
    # A measured field may have a generic speed variable rather than the
    # exact compound in the book. Require the same literal measurement in two
    # exercise turns, the field in the current request and the source text.
    if unit not in words and (len(prompts)!=4 or unit not in prompts[-1] or '速度' not in words or op[4]!='速'):return []
    pair=_swapped_order(action,given,words,setup,confirmed_speed=unit if len(prompts)==4 else None)
    if len(pair)!=1 or op[3] not in pair[0] or len(pair[0])>25:return []
    return [move,pair[0],op[1]]


def comparison_setup(question,prompts,words):
    """Recover only the two named materials and a closed comparison setting."""
    if not prompts or any(_PERSONAL.search(s) or _CUT.search(s) or _DOC.search(s) or _SWITCH.search(s)
                          or _UNSAFE.search(s) or re.search('档案|个人|病历|简历|身份证|记录单',s)
                          for s in [*prompts,question]):return []
    again=bool(re.search('前后|前面|之前|刚才',question) and re.search('两种|这两|两者',question)
               and re.search('比较|比法|对照|办法|方法',question))
    change=prompts[-1] if again else question
    older=prompts[:-1] if again else prompts
    if (not 1<=len(older)<=3 or not re.search('说错|比的是|比较的是|原来比|改成比较|我刚才说反',change)
            or re.search('(?:不是|并非|别用|不再|不要|取消|无关|不提|作废|忘记|不看|不比较|换题)',change+question)):
        return []
    setting=re.search(r'((?:不同|相同)(?:时间|时次|时刻|位置|高度|深度|温度|批次)的([一-鿿]{2,6}?[图表谱线式]))(?=[，。？；,?！]|$)',change)
    if not setting:return []
    fixed=setting[2]
    if fixed not in words:return []
    def pair(s):
        for match in re.finditer('([一-鿿]{2,7}'+fixed[-1]+')([和与、])([一-鿿]{2,7}'+fixed[-1]+')',s):
            for width in range(min(len(match[1]),len(match[3])),2,-1):
                a,b=match[1][-width:],match[3][:width]
                if a!=b and fixed in (a,b) and a in words and b in words:
                    yield a+match[2]+b
                    break
    choices={p for s in older for p in pair(s)}
    if len(choices)!=1:return []
    named=choices.pop()
    if any(re.search('更正|改为|改了|反过来|不一样的|换成|改成|不同的|说错|其实|否定|重新|题外话|别的|不再',s) for s in older):return []
    previous=re.findall('同一(?:位置|测点|站点|站|高度|批次|层次|时刻|地点|时间)',older[-1])
    fixed_axis=previous if len(previous)==1 and not re.search('不是|不同|不在|是否|是不是|并非|无法确定|可能|也许|否',older[-1]) else []
    for group in (('时间','时次','时刻'),('位置','地点','站','测点'),('高度','深度','层次'),('批次',)):
        if any(x in setting[1].split('的',1)[0] for x in group) and any(x in value for value in fixed_axis for x in group):
            fixed_axis=[]
    if again:named=_marked_object(named,older,words)
    selected=[named,*fixed_axis,*([setting[1]] if again else [])]
    if any(v in question or any(v==text.strip(' 。！!？?') for text in prompts) for v in selected):return []
    return selected


def extract(question,prompts,evidence):
    """Input must have already been narrowed to the current, uninterrupted task."""
    if (prompts and len(prompts)<=8 and isinstance(question,str) and 1<=len(question)<=300
            and all(isinstance(x,str) and 1<=len(x)<=300 and not any(p.search(x) for p in
                    (_SWITCH,_DOC,_UNSAFE,_PERSONAL,_CUT)) for x in prompts)
            and re.search('加倍|翻倍|减半',prompts[-1]) and _TRAVEL.search(prompts[-1])):
        return changed_motion(question,prompts[-1],evidence)
    compare_only=not _LINK.search(question)
    combined=bool(re.search('图|曲线',question) and re.search('公式|算式|方程',question)
                  and re.search('两个说法|两种说法|一起讲|结合起来|对照讲|联系起来',question))
    if (not prompts or len(prompts)>8 or (compare_only and not combined and not re.search('前后两种|前后两者',question))
            or any(not isinstance(s,str) or not 1<=len(s)<=300 or _UNSAFE.search(s)
                   or _SWITCH.search(s) or _PERSONAL.search(s)
                   or _CUT.search(s) for s in [question,*prompts])
            or any(_DOC.search(s) for s in prompts)):return []
    words='\n'.join(item['text'] for item in evidence)
    if _DOC.search(question):
        # A typed practice question can mention the learner's medium. Actual
        # documents, images, quantities and the contents of notes remain excluded.
        # The only allowed spans here are a direction and invariant properties
        # from the preceding typed exercise, within the closed vocabulary below.
        check=bool(re.search('用(?:刚才|前面|之前|上面)的.{1,12}(?:查|核|检验|验证)',question)
                   and re.search('笔记[中里](?:写|记)',question))
        limits=bool('公式' in question and '截图' in question and re.search(
                    '(?:刚才|前面|之前|上面)的(?:例子|条件|情形|题设|假设)',question)
                    and re.search('判断不了|无法判断|不能判断|无法确定',question))
        if not (check or limits) or _DOC.search(question.replace('笔记' if check else '截图','',1)):return []
        if re.search('你能看到|发过|相册|私人|读出|写在哪|图片|之前的回答|照片|手写',question):return []
        values=_unchanged_motion(question,prompts,words,literal_only=True)
        if check and len(values)==1 and re.fullmatch(r'(?:都|全|均)'+_MOVE,values[0]):
            return _exchange_steps(question,prompts,words,values[0]) or values
        if (limits and len(values)==2 and re.fullmatch('只'+_MOVE,values[0])
                and re.fullmatch(_PROPERTY+'(?:和|与)'+_PROPERTY+'都(?:没变|不变|没有变化|保持不变)',values[1])):
            return values
        return []
    if not combined and re.search('两个说法|两种说法',question):return []
    if combined:
        # Only a literal trajectory, following an explicit addition to the
        # same exercise. Do not send the mover or the student's conclusion.
        given=re.fullmatch(r'(?:刚才|之前)?(?:忘了说|补充一下|补充)[，,：:][一-鿿]{1,4}(?:正好|恰好|刚好)('
                           +_TRAVEL.pattern+r')[，,](?:原来|刚才|之前)的(?:判断|结论|结果|算法|做法)[^，,。！？\n]{1,10}[？?]',prompts[-1])
        if (given and given[2] in words and given[1] not in question
                and not re.search('朋友|同学|老师|家人|亲人|小区|名字|姓名|同事|他|她|你|我|不|没有|假如|人员|可能|也许|并非',prompts[-1])
                and not re.search('别|不看|不管|不用|不再|改|重新|另|忽略|换|新题|相反|撤销|取消|跳过|放弃|其他|无关',question)):
            return [given[1]]
        return []
    if not compare_only:
        retained=_paired_speed(question,prompts[-1],words)
        if retained:return retained
    pair=comparison_setup(question,prompts,words)
    if pair or compare_only:return pair
    pair=_swapped_order(question,prompts[-1],words,prompts[-2] if len(prompts)>1 else '') or _opposite_sides(question,prompts,words)
    if pair:return pair
    motion=_unchanged_motion(question,prompts,words)
    if motion:return motion
    if re.search('其实是|其实都|改成|替换成',question) and not _QUANTITY.search(question):return []
    # An unchanged property of the same exercise still applies to an
    # immediate question about which unknowns prevent a calculation.
    kept=bool(re.search('照旧|其余不变|其他条件不变|别的.*不变',question))
    if (not kept and re.search('这次|这题|本题',question)
            and re.search('缺哪些|缺什么|还差什么|哪些量|算不了|还缺|不能计算',question)
            and not re.search('改成|换成|换到|如果|假如|其他题|另一|反过来|改为|相反|变为',question)
            and re.search('照旧|其余不变|其他条件不变|别的.*不变',prompts[-1])):
        kept=True
    used={}
    in_current={_family(m['unit']) for m in _QUANTITY.finditer(question)}
    for prev in prompts[-4:]:
        if _CHANGE.search(prev) and re.search('可能|猜|应该是|也许|不记得|大概',prev):return []
        group={}
        for piece in re.split(r'[，,。；;！!?？\n]',prev):
            if not piece or len(piece)>50 or _ALT.search(piece):continue
            if (_ALT.search(prev.split(piece,1)[0]) and not _CHANGE.search(piece)
                    and not re.search('已知|假定|题目给|假设|给定|补充',piece)):continue
            if kept:
                same=re.search(r'(?<!不)同(方向|速度|长度|高度|温度|质量|大小|角度|半径|频率|强度|密度|体积|面积|宽度|时刻|距离)的',piece)
                if (same and same[1] in words and same[1] not in question
                        and not re.search('否定|不相同|并非|不是|不再|说错|猜|假如|是否|我认为|就算|即使',piece)
                        and not any(same[1] in msg and re.search('改为|相反|变成|不同|不一样',msg) for msg in prompts)):
                    group.setdefault('property',[]).append(('',same[0][:-1]))
            if re.search('吗$|呢$|能知道|不再|不要|没有|不是|无法|并不|不在|不向|假说|是不是|能不能|是否|可能|怎么|如何|多少|哪[个里儿边]|为什么',piece):continue
            parsed=_quantity(piece,words)
            if parsed:
                k,num,span=parsed
                group.setdefault(k,[]).append((num,span))
            for m in _POSITION.finditer(piece):
                if not re.search(r'假设|已知|假定|给定|题设|条件|正往|正在|正向|位于',prev):continue
                if len(m[0])<3:continue
                k='location' if m[0].startswith(('在','位于')) else 'direction'
                group.setdefault(k,[]).append(('',m[0]))
            for m in _TRAVEL.finditer(piece):
                if m[1] in words:group.setdefault('path',[]).append(('',m[0]))
        for key,values in group.items():
            # Prefer a later explicit correction. Conflicting unlabelled cases are unsafe.
            used[key]=values if key not in used or _CHANGE.search(prev) else []
    result=[]
    for key,values in used.items():
        if key in in_current:
            # A changed component can be identified unambiguously only when the
            # student names its value and distinguishes it from the other one.
            current=[m[0] for m in _QUANTITY.finditer(question) if _family(m['unit'])==key]
            if not (len(current)==1 and len(values)==2
                    and sum(num==current[0] for num,_ in values)==1
                    and re.search(r'同样|仍是|仍然|还是|依旧',question)
                    and not re.search('撤|不要|不用|其他|其余|都改|两个|同时|一起|取消|换题|不再|忘|另一',question)):continue
            amounts=[_QUANTITY.fullmatch(num) for num,_ in values]
            if (not all(amounts) or amounts[0]['unit']!=amounts[1]['unit']
                    or len({float(a[0][:-len(a['unit'])]) for a in amounts})!=2):continue
            values=[v for v in values if v[0]!=current[0]]
        if len(values)!=1:continue
        if key=='location' and re.search('换到|改到|换成|换个|移到|转到|回到',question):continue
        if key in ('path','location','direction') and re.search('换成|改为|改成|反过来|相反|变为',question):continue
        span=values[0][1]
        if (not 2<=len(span)<=25 or span in question or span in result
                or not any(span in p and p.strip(' 。！!')!=span for p in prompts)):continue
        result.append(span)
    return result if len(result)<=3 and sum(map(len,result))<=50 else []


def carry(record,evidence):
    if (os.environ.get('LOCALMM_REVIEW_GIVENS')!='1' or record.get('allow_codex') is not True
            or record.get('attachments_input') or record.get('temporary_document_context')
            or record.get('user_images') or record.get('bookmark_only') or record.get('note_navigation_enabled')):return []
    ctx=record.get('conversation_input') or {}
    task=record.get('study_task') or {}
    if (ctx.get('omitted_messages')!=0 or 'focus_pair' in ctx or task.get('switched')
            or task.get('recall') or task.get('local_document')
            or (record.get('conversation') or {}).get('action') not in
                ('resolved','check_followup_attempt','preserve_latest_measurement')):return []
    prompts=[m['content'] for m in ctx.get('messages',[]) if m.get('role')=='user']
    return extract(record['query'],prompts,evidence)


def notice(values):
    if not values:return ''
    return '\n\n本轮为 Codex 准备的补充题设（取自你在本题的描述）\n\n'+'　·　'.join('「'+s+'」' for s in values)
