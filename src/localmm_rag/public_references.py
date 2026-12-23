"""Experimental public citations: exact provider references, host-owned URLs."""
from .public_answer import PUBLIC_SYSTEM,_WEB_REF,_plain,public_schema,validate_public

REFERENCE_SYSTEM=PUBLIC_SYSTEM+'''
本次采用provider_ref_v1来源协议，覆盖上述由模型填写来源URL的格式要求：sources每项只写id和ref_id，例如{"id":"W1","ref_id":"turn1view0"}。ref_id必须逐字使用本轮web_search工具真实返回的引用编号，优先已经打开的turnNviewM；也可用本轮搜索编号但须说明原页核验不足。不要填写、改写或猜URL和title，程序会从实际工具结果绑定这两项。不存在的编号不能编造，不能用W1代替工具ref。正文仍用source_ids关联W编号，其他claim/公式/图片候选限制保持。'''


def reference_schema():
    """Model controls citation selection, never the source address or title."""
    schema=public_schema()
    schema['properties']['sources']['items']={'type':'object','properties':{
      'id':{'type':'string'},'ref_id':{'type':'string'}},'required':['id','ref_id'],'additionalProperties':False}
    return schema


def validate_reference_public(raw,audit):
    """Resolve only this task's observed references, then reuse all old guards."""
    if not isinstance(raw,dict) or not isinstance(raw.get('sources'),list) or len(raw['sources'])>8:
        raise ValueError('Invalid bounded reference source list')
    resolved=[];selected=[]
    registry=audit.get('reference_sources',{})
    for source in raw['sources']:
        if not isinstance(source,dict) or set(source)!={'id','ref_id'}:
            raise ValueError('Reference source requires only id and ref_id')
        ref=_plain(source['ref_id'],40)
        # Unlike free text, a provider reference is an exact identity. Do not
        # silently trim a malformed identifier into a valid observed one.
        if ref!=source['ref_id'] or not _WEB_REF.fullmatch(ref):raise ValueError('Invalid provider reference')
        if ref in audit.get('reference_conflicts',[]):raise ValueError('Conflicting provider reference URLs')
        item=registry.get(ref)
        if not isinstance(item,dict):raise ValueError('Provider reference was not observed in this lookup')
        resolved.append({'id':source['id'],'url':item['url'],'title':item['title']})
        selected.append(ref)
    answer=validate_public({**raw,'sources':resolved},audit)
    for source,ref in zip(answer['sources'],selected):source['provider_ref_id']=ref
    answer['source_binding']='provider_ref_v1'
    return answer
