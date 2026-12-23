"""Read-only note pointers to current corpus candidates, never old-answer evidence.

This helper is not wired into chat. Normal retrieval and current-question
ranking/sufficiency checks remain necessary, including on an empty result.
"""
from copy import deepcopy
import math
import time

from .learning_notes import _actor,_anchor
from .note_search import _profile,_vector


def collect_note_candidates(search,owner,profile,vector,index,*,threshold,limit,max_candidates,budget_seconds,exclude_trace_id=None):
    """Return IDs plus private audit; all checks describe a read-time snapshot.

    The caller must never send the private audit or old note text as E evidence.
    Candidate overflow/timeout disables this optional branch, without trimming
    the private checked-ID list or declaring that the books have no answer.
    """
    _actor(owner);profile=_profile(profile);_vector(vector,profile['dimensions'])
    members=[m for _,m in index.members] if hasattr(index,'members') else [index]
    if not members or any(_profile(m.manifest)!=profile for m in members):raise ValueError('Current selected embedding profile differs')
    if type(limit) is not int or not 1<=limit<=10:raise ValueError('Invalid note limit')
    if type(max_candidates) is not int or not 1<=max_candidates<=512:raise ValueError('Invalid candidate limit')
    if type(threshold) not in (int,float) or not math.isfinite(threshold) or not 0<=threshold<=1:raise ValueError('Invalid threshold')
    if type(budget_seconds) not in (int,float) or not math.isfinite(budget_seconds) or not 0<=budget_seconds<=5:raise ValueError('Invalid candidate budget')
    started=time.perf_counter();deadline=started+budget_seconds
    result={'status':'complete','candidate_ids':[],'audit':{'navigation':{},'notes':[],
        'eligible_candidate_ids':[],'source_snapshot_only':True,'old_answer_as_evidence':False}}

    def finish(status):
        elapsed=time.perf_counter()-started
        if status=='complete' and elapsed>=budget_seconds:status='budget_exhausted'
        result['status']=status
        if status!='complete':result['candidate_ids']=[]
        result['audit']['seconds']=elapsed
        return result

    remaining=deadline-time.perf_counter()
    if remaining<=0:return finish('budget_exhausted')
    try:
        navigation=search.related(owner,profile,vector,index,exclude_trace_id=exclude_trace_id,
            threshold=threshold,limit=limit,budget_seconds=min(5.,remaining))
        # Navigation items contain old question labels. Only scoring/provenance
        # metadata survives in this private audit; no question or answer text.
        result['audit']['navigation']={k:deepcopy(navigation[k]) for k in
            ('status','profile','query_vector_sha256','threshold','scores','seconds') if k in navigation}
        if time.perf_counter()>=deadline:return finish('budget_exhausted')
        if navigation['status']!='complete':return finish(navigation['status'])
        groups=[]
        for item in navigation['items']:
            if time.perf_counter()>=deadline:return finish('budget_exhausted')
            audit={'note_id':item['note_id']};result['audit']['notes'].append(audit)
            try:
                record=search.store.get(item['note_id'],owner)
                revision=search.reviews.status(record)
                if revision['status']!='active':audit['decision']='inactive';continue
                originals=search.store.originals(item['note_id'],owner,index)
                ids=[]
                for source in originals:
                    current=index.chunks.get(source['chunk_id'])
                    if current is None or _anchor(current,{'id':source['evidence_id'],**source})!={k:v for k,v in source.items() if k!='text'}:
                        raise ValueError('Source changed during candidate binding')
                    ids.append(source['chunk_id'])
                latest=search.reviews.status(record)
                if latest['status']!='active' or latest['revision']!=revision['revision']:
                    audit['decision']='review_changed';continue
                audit.update(revision=latest['revision'],decision='source_checked',candidate_ids=ids)
                groups.append((record,audit,ids))
            except (ValueError,KeyError,TypeError,OSError) as error:
                audit.update(decision='unavailable_or_changed',error_type=type(error).__name__)
        # A user may flag a record after navigation but before candidate use.
        # Recheck here; a future integration still needs its own pre-use gate.
        eligible=[]
        for record,audit,ids in groups:
            latest=search.reviews.status(record)
            if latest['status']!='active' or latest['revision']!=audit['revision']:
                audit['decision']='review_changed';continue
            eligible.extend(ids)
        eligible=list(dict.fromkeys(eligible));result['audit']['eligible_candidate_ids']=eligible
        if time.perf_counter()>=deadline:return finish('budget_exhausted')
        if len(eligible)>max_candidates:return finish('candidate_limit_exceeded')
        result['candidate_ids']=eligible
        return finish('complete')
    except Exception as error:
        # Optional evidence augmentation must not discard normal retrieval.
        result['audit']['error_type']=type(error).__name__
        return finish('unavailable')
