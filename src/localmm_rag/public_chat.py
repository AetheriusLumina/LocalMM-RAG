"""Opt-in public lookup routing with one finite attempt and honest failure."""
import time
from urllib.error import URLError

from .cancellation import RequestCancelled,report_progress
from .public_answer import public_render,strict_book_request


def configure_public_lookup(engine,*,enabled):
    """Explicit product-startup policy; other engine factories stay offline by default.

    Validate before changing either switch so an older fallback cannot leave
    the product enabled with the obsolete free-URL citation protocol.
    """
    identity=getattr(engine,'runtime_identity',None);fallback=getattr(engine,'fallback',None)
    if type(enabled) is not bool:raise ValueError('Expected an explicit public lookup boolean')
    if not isinstance(identity,dict) or type(getattr(fallback,'public_reference_binding',None)) is not bool:
        raise ValueError('Public lookup requires reference binding and runtime identity support')
    engine.public_lookup_enabled=enabled
    fallback.public_reference_binding=enabled
    identity['public_lookup']={'enabled':enabled,'implementation':'approved_concept_rescue',
      'source_binding':'provider_ref_v1' if enabled else 'disabled','scope':'unsupported_text_concepts',
      'input_policy':'only_current_and_resolved_questions','attempt_limit':1,'no_network_question_guard':False}


def public_eligible(query,*,enabled=False,online=False,has_evidence=False,local_answer=None,visual=False,reasoning=False,
                    resolved_query=None,scope_context=None,requires_document_context=False):
    # This only withholds the question-only branch. A supplied-document task
    # can still use the ordinary evidence-aware Codex review with online=True.
    if requires_document_context:return False
    if not enabled or not online or visual or reasoning or strict_book_request(query):return False
    if resolved_query is not None and strict_book_request(resolved_query):return False
    if scope_context is not None:
        if not isinstance(scope_context,dict):return False
        # Only actual prior user constraints can narrow source scope; an old
        # assistant statement cannot grant permissions or become evidence.
        if any(strict_book_request(m.get('content','')) for m in scope_context.get('messages',[])
               if isinstance(m,dict) and m.get('role')=='user'):return False
    if not has_evidence:return True
    # This is only the model's lack of an acknowledged support claim, not a
    # proof that the books contain no answer. Retain every original E privately.
    return bool(isinstance(local_answer,dict) and local_answer.get('status')=='insufficient'
      and local_answer.get('evidence_ids')==[])


def run_public_chat(engine,query,original_query,record,deadline,started):
    record['public_lookup']={'reason':'no_selected_evidence' if not record.get('evidence') else 'local_insufficient_without_cited_support',
      'input_policy':'only_current_and_resolved_questions','attempt_limit':1,
      'local_absence_proven':False,'original_material_retained_locally':True}
    record['images']=[];record['user_images']=[]
    try:
        report_progress('public_lookup')
        trace=engine.fallback.generate_public(query,original_question=original_query,deadline=deadline,choice=record.get('codex_choice'))
        record['generation']=trace
        answer=trace['public_answer'];record['public_answer']=answer
        record['answer']={'status':answer['status'],'answer':public_render(answer),'evidence_ids':[]}
        rendered=record['answer']['answer']+'\n\n本次由 Codex 公开查证回答；未把所选教材内容发送给该分支。'
        return {'answer':rendered,'status':answer['status'],'trace_id':record['trace_id'],
          'seconds':time.perf_counter()-started,'answer_origin':'public_web','sources':[],
          'web_sources':answer['sources'],'public_image_candidates':answer['images'],
          'visual_status':'not_read','requires_network':True,
          'supplements':{'images':[],'formulas':[],'skipped':[]},
          'answered_by':{'backend':'codex','model':trace.get('model'),'reasoning_effort':trace.get('reasoning_effort')}}
    except RequestCancelled:
        raise
    except (ValueError,RuntimeError,URLError,TimeoutError,OSError) as error:
        trace=getattr(error,'codex_trace',None)
        if trace is not None:record['public_failure_trace']=trace
        record['public_lookup']['error']=type(error).__name__+': '+str(error)
        kind=trace.get('failure_kind') if isinstance(trace,dict) else None
        if kind=='usage_limit':explanation='在线额度当前不足'
        elif kind=='tool_unavailable':explanation='公开检索工具当前不可用'
        elif isinstance(error,TimeoutError) or kind=='timeout':explanation='公开查证超时'
        elif kind=='network' or isinstance(error,(URLError,ConnectionError)):explanation='公开查证连接中断'
        else:explanation='公开来源或回答未通过本次校核'
        text='本轮未获得足够本地支持；'+explanation+'，暂不能交付有据的公开解释。未自动重试。可稍后继续，或补充更明确的问题/资料。'
        record['answer']={'status':'insufficient','answer':text,'evidence_ids':[]}
        return {'answer':text,'status':'insufficient','trace_id':record['trace_id'],'seconds':time.perf_counter()-started,
          'answer_origin':'public_lookup_unfinished','sources':[],'web_sources':[],'requires_network':True,
          'visual_status':'not_read','answered_by':{'backend':'system','model':None,'reasoning_effort':None}}
