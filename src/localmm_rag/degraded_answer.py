"""One bounded local text opportunity after an observed online outage.

Citation validation is a delivery guard, not a factual correctness score.
Original inputs, failed output and the unmodified provider error remain audited.
"""
import json
import time
from urllib.error import URLError

from .evidence import validate_answer
from .generation import InferenceError
from .local_answer import canonical_answer,local_answer_schema,local_system
from .cancellation import checkpoint


def online_outage(trace):
    """Only host transport/provider receipts justify another local attempt."""
    return bool(trace and (trace.get('failure_kind') in ('usage_limit','timeout','network') or
        any(trace.get('transport_diagnostics',{}).get(key,0)>0
            for key in ('stream_disconnected_events','reconnect_events'))))


def local_after_outage(engine,record,verified_ids,base_system):
    state=record.setdefault('degraded_local',{})
    prior=record.get('local_answer_before_online') or (record.get('codex_local_draft') or {}).get('validated_answer')
    if prior is not None:
        try:
            answer=validate_answer(prior,verified_ids)
            state['mode']='reuse_validated_local'
            return answer
        except ValueError as error:
            state.update(mode='invalid_prior',error=str(error))
            return None  # An invalid prior must not cause a third local retry.
    if record.get('answer_attempts') or record.get('local_errors'):
        state['mode']='prior_local_attempt_failed';return None
    if not online_outage(record.get('codex_failure')):
        state['mode']='not_observed_online_outage';return None
    if not hasattr(engine,'generator'):
        state['mode']='local_generator_unavailable';return None
    deadline=record.get('deadline')
    if deadline is None or deadline-time.monotonic()<2:
        state['mode']='no_remaining_budget';return None
    original=record.get('evidence',[])
    original_ids={e['id'] for e in original}
    current=record.get('codex_evidence') or original
    allowed=set(record.get('local_context',{}).get('evidence_ids',original_ids))
    # A bounded reader may already have acquired complete source-bound page
    # text. Retain those new E items; P previews never enter this bundle.
    allowed.update(e['id'] for e in current if e['id'] not in original_ids
        and e.get('content_type') in ('page','native_candidate_context') and e.get('source_chunk_ids'))
    allowed &= set(verified_ids)
    bundle=[e for e in current if e['id'] in allowed
        and e.get('source_kind')!='user_upload' and isinstance(e.get('text'),str) and e['text'].strip()]
    if not bundle:
        state['mode']='no_current_text_evidence';return None
    ids=[e['id'] for e in bundle]
    user=json.dumps({'question':record.get('conversation',{}).get('resolved_query') or record['query'],
        'original_question':record['query'],'evidence':bundle},ensure_ascii=False)
    if len(user)>22000:
        state['mode']='complete_text_exceeds_budget';return None
    system=local_system(base_system)+('\n本次在线核验未完成。你仅提供文字证据明确支持的部分；'
        '先定义对象、方向和适用条件。不得声称看过任何图片、核验原页或完成独立推断。'
        '图上细节、现场判断和缺少观测的部分明确说尚不能确定，不用常识填空。')
    state.update(mode='one_local_text_attempt',evidence_ids=ids,request={'system':system,'user':user})
    try:
        checkpoint()
        trace=engine.generator.generate(system,user,schema=local_answer_schema(ids),
            max_tokens=1800,num_ctx=16384,deadline=deadline)
        state['attempt']=trace
        checkpoint()
        answer=canonical_answer(json.loads(trace['content']),ids)
        state['validated_answer']=answer
        return answer
    except (ValueError,RuntimeError,URLError,TimeoutError,OSError) as error:
        state['error']=f'{type(error).__name__}: {error}'
        if isinstance(error,InferenceError):state['attempt']=error.trace
        return None
