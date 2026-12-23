"""Intent routing for requested inference audits, never a factual truth check."""
import re


INFERENCE_AUDIT_INSTRUCTIONS='''本题明确要求核查推断。先定义被比较的对象、方向/观察视角、单位和适用条件，再区分：当前证据直接支持什么、只能提供哪些线索、还不能推出什么及缺少哪些资料。
逐项检查前提是否齐全、必要条件是否被误当充分条件、比例或比较时其他条件是否一致；不要以复述现象代替解释原因。只根据当前E或实际附件作判断，不把本地自报answered或检索分数当作证明；不足项明确说明并使用相应partial/insufficient状态。'''


def inference_audit(query):
    """Recognize explicit audit wording without routing domain terms alone.

    These bounded surface patterns have false negatives and false positives.
    They reserve a stronger reviewer for a requested reasoning task; neither a
    match nor its absence certifies difficulty, relevance or factual correctness.
    """
    if not isinstance(query,str):return None
    text=re.sub(r'\s+',' ',query.strip())
    reasons=[]
    if re.search(r'(?:仅凭|只凭|单凭|只看|仅看|单靠|仅靠).{0,100}(?:判断|推断|推出|断定|确定|证明|说明)',text):
        reasons.append('single_factor_inference')
    if re.search(r'(?:能否|可否|是否能|能不能|可不可以).{0,64}(?:推断|推出|断定|证明|推导)|(?:据此|由此).{0,32}(?:判断|推断|推出|断定)',text):
        reasons.append('requested_inference')
    if re.search(r'(?:是否|是不是|会不会|能否|就).{0,40}(?:必然|一定|足以)|(?:必然|一定).{0,80}[?？吗]',text):
        reasons.append('sufficiency_or_necessity')
    if re.search(r'(?:核查|核对|验证|审查|检查).{0,64}(?:推理|推断|论证|结论|因果|推导)',text):
        reasons.append('explicit_reasoning_review')
    combined=re.search(r'(?:结合|综合)(.{1,140}?)(?:判断|诊断|推断|推出|预报)',text)
    if combined:
        # “综合诊断的适用条件和判断标准” names a topic; it does not
        # ask us to combine observations and perform a diagnosis. Conversely,
        # explicit “多个条件/多项观测” need no enumerating punctuation.
        material=combined[1]
        topic=re.search(r'是什么|什么意思|什么叫|^[^，。！？?]{1,16}的(?:定义|概念|原理|适用条件|用途|意义|作用)',material)
        collective=re.search(r'多(?:个|项|种|方面)?(?:条件|观测|资料|因素|证据|来源)|多源|各项|上述|这些',material)
        if not topic and (collective or re.search(r'[,，、和与及]',material)):
            reasons.append('multiple_condition_diagnosis')
    if re.search(r'\b(?:can|could|does|would)\b.{0,100}\b(?:infer|conclude|prove|imply)\b',text,re.I) and re.search(r'\b(?:solely|only|alone|necessarily|from)\b',text,re.I):
        reasons.append('explicit_inference_english')
    return {'policy':'inference_audit_v1','rules':reasons,'scope':'request_intent_heuristic'} if reasons else None
