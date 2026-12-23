"""Aggregate observations. A human must still judge evidence and subject matter."""
from collections import Counter
from math import ceil, isfinite
from pathlib import Path
from statistics import mean, median
import argparse
import hashlib
import json

# A pair is [events, opportunities]. Never silently turn missing labels into zero.
METRICS = {
    'read': ('read_items', 'page_opened'),
    'find': ('retrieved', 'covered_evidence'),
    'cite': ('supported_citations', 'supported_claims'),
    'answer': ('fully_correct', 'correct_reasoning', 'complete_delivery'),
    'limits': ('correct_refusal', 'false_refusal', 'false_premise_corrected'),
    'teach': ('followup', 'first_error', 'hint_leak', 'actionable_guidance'),
    'review': ('missed_review', 'corrected', 'regressed', 'reviewed_not_delivered'),
    'memory': ('recalled', 'stale', 'unauthorized'),
    'service': ('failed', 'timeout', 'recovered'),
}


def times(values):
    data = sorted(v for v in values if v is not None)
    if any(type(v) not in (int, float) or not isfinite(v) or v < 0 for v in data):
        raise ValueError('Invalid time')
    if not data:
        return None
    return dict(n=len(data), mean_ms=round(mean(data), 3), median_ms=median(data),
                p90_ms=data[ceil(len(data)*.9)-1], max_ms=max(data))


def score(rows):
    if not rows or len({r['id'] for r in rows}) != len(rows):
        raise ValueError('Use one batch only, with one row per scheduled turn')
    events = {key: [] for keys in METRICS.values() for key in keys}
    for r in rows:
        observed = dict(r.get('observed', {}))
        if r.get('anchor_top5') is not None:
            if type(r['anchor_top5']) is not bool or 'retrieved' in observed:
                raise ValueError('Invalid or duplicate retrieval label')
            observed['retrieved'] = [int(r['anchor_top5']), 1]
        for key, (a, b) in observed.items():
            if key not in events or type(a) is not int or type(b) is not int or not 0 <= a <= b or not b:
                raise ValueError('Invalid observation: ' + key)
            if key in ('fully_correct','complete_delivery','failed') and b != 1:
                raise ValueError('One whole-turn label expected')
            events[key].append((a,b))
    out = {'scheduled':len(rows), 'status':dict(Counter(r.get('status','unknown') for r in rows))}
    for dim, keys in METRICS.items():
        out[dim] = {}
        for key in keys:
            selected = events[key]
            a,b = sum(x[0] for x in selected),sum(x[1] for x in selected)
            incomplete = key in ('fully_correct','complete_delivery','failed') and len(selected)!=len(rows)
            out[dim][key] = None if b==0 else dict(events=a,opportunities=b,observed_turns=len(selected),
                rate=None if incomplete else round(a/b,6))
    out['service']['first_text'] = times(r.get('first_valid_ms') for r in rows)
    out['service']['completion'] = times(r.get('ms') for r in rows)
    out['service']['backend'] = times(r.get('backend_ms') for r in rows)
    return out


# Confirmed project criteria. The ordinary score() report remains descriptive.
STRICT = {
    'read': ('read_items',), 'find': ('retrieved','covered_evidence'),
    'cite': ('supported_citations','supported_claims'),
    'answer': ('fully_correct',),
    'limits': ('correct_refusal','false_refusal','false_premise_corrected'),
    'teach': ('followup','first_error','actionable_guidance','hint_leak'),
    'review': ('corrected','missed_review','regressed'),
    'memory': ('recalled','stale','unauthorized'),
}
ZERO = {'regressed','unauthorized','hint_leak'}
ERROR_RATES = {'false_refusal','missed_review','stale'}


def verify_review(row,ref):
    """Cross-check a private scoped text job. Never return source text or paths."""
    def require(condition):
        if not condition:
            raise ValueError('Inconsistent review receipt for '+row['id'])

    def load(file,digest=None):
        data=Path(file).read_bytes()
        if digest is not None:
            require(hashlib.sha256(data).hexdigest()==digest)
        return json.loads(data.decode('utf-8-sig'))

    require(all(isinstance(ref[k],str) and len(ref[k])==64 for k in ('browser_sha256','trace_sha256')))
    require(all(row.get(k)==ref[k] for k in ('browser_sha256','trace_sha256')))
    ui=load(ref['browser'],ref['browser_sha256'])
    t=load(ref['trace'],ref['trace_sha256'])
    require(ui['id']==row['id'] and ui['operable']==row['ms'] and ui['local'] is False
            and ui['http']==200 and ui['answer'].strip() and ui['question']==t['query'])
    require(t['allow_codex'] is True and t['fallback_reason']=='source_text_review'
            and t['source_support']['review'] is True)
    g=t['generation']
    job=Path(ref['job'])
    require(job.name==g['job_id'] and g['lookup_mode']=='scoped_text_review'
            and g['returncode']==0 and g['requires_network'] is True and not g['images'])
    receipt=load(job/'scoped_transport.json')
    require(receipt==g['scoped_transport'] and receipt['validated'] is True
            and receipt['answer_matches'] is True and receipt['tool_events']==0
            and receipt['logical_calls']==1 and receipt['cli_exit']==0
            and receipt['selected_model']==g['model']==ui['model']
            and receipt['selected_effort']==g['reasoning_effort']==ui['effort'])
    require(load(job/'answer.json')==json.loads(g['content']))
    require(isinstance(g['source_input_sha256'],str))
    req=load(job/'source_input.txt',g['source_input_sha256'])
    require(req['question']==ui['question'] and req['evidence'])
    full={e['id']:e for e in t['codex_evidence']}
    sent={e['id']:e['text'] for e in req['evidence']}
    cuts={e['id']:e for e in t['source_review_selection']}
    require(len(sent)==len(req['evidence']) and full.keys()==sent.keys()==cuts.keys())
    for key,excerpt in sent.items():
        source=full[key]['text']
        spans=cuts[key]['source_ranges']
        require(excerpt.strip() and full[key]['chunk_id']==cuts[key]['chunk_id']
                and all(0<=a<b<=len(source) for a,b in spans)
                and excerpt=='\n[…]\n'.join(source[a:b] for a,b in spans))
    draft=(t.get('local_answer_before_online') or {}).get('answer','')
    completed={a['model_digest'] for a in t.get('answer_attempts',[])
               if a.get('model_digest') and a['response']['done'] is True
               and a['response']['model']==a['request']['model'] and a['content'].strip()}
    local=bool(completed)
    for claim in req['draft_claims']:
        require(local and claim['text'].strip() and claim['text'] in draft
                and claim['evidence_ids'] and set(claim['evidence_ids'])<=sent.keys())
    delivery=(t.get('source_review_delivery') or {}).get('delivered_status')
    if delivery:
        require(t.get('answer',{}).get('status')==delivery)
    paired=bool(req['draft_claims'])
    if t.get('source_review_mode')=='independent_text':
        require(req['draft_claims']==[] and set(req)<={'question','resolved_question','evidence','draft_claims','source_groups','source_topic','exercise_givens'})
        if t.get('review_input_policy')=='question_and_scoped_text':
            require('resolved_question' not in req and all(set(e)=={'id','text'} for e in req['evidence']))
        groups={}
        for part in req['evidence']:
            ref_key=full[part['id']].get('book_ref')
            if ref_key:
                groups.setdefault(ref_key,[]).append(part['id'])
        if 'exercise_givens' in req or 'review_exercise_givens' in t:
            import re
            extra=req.get('exercise_givens')
            ctx=t.get('conversation_input') or {}
            require(t.get('review_input_policy')=='question_and_scoped_text'
                    and not t.get('attachments_input') and not t.get('temporary_document_context')
                    and ctx.get('omitted_messages')==0 and 'focus_pair' not in ctx)
            prompts=[m['content'] for m in ctx['messages'] if m['role']=='user'][-4:]
            require(isinstance(extra,list) and 0<len(extra)<=3 and extra==t.get('review_exercise_givens'))
            require(all(isinstance(s,str) and 2<=len(s)<=25 and not re.search(r'[，。；？!@<>]|[0-9]{5}',s)
                        and any(s in p and s!=p.strip(' 。！!') for p in prompts)
                        and '「'+s+'」' in ui['answer'] for s in extra))
            require(sum(map(len,extra))<=50 and len(set(extra))==len(extra))
        if 'source_topic' in req or 'review_source_topic' in t:
            import re
            focus=req.get('source_topic')
            require(isinstance(focus,dict) and focus==t.get('review_source_topic')
                    and set(focus)=={'id','text'} and focus['id'] in sent
                    and isinstance(focus['text'],str) and re.fullmatch('[一-鿿]{3,7}',focus['text'])
                    and focus['text'] in sent[focus['id']]
                    and len({v for v in sent.values() if focus['text'] in v})>=2)
        if 'source_groups' in req or 'review_groups' in t:
            require(len(groups)>1 and list(groups.values())==req.get('source_groups')==t.get('review_groups'))
        require(json.loads(g['content'])['upstream_review']['draft_check']['decision']=='not_provided')
        paired=bool(local and draft and t['local_answer_before_online']['status'] in ('answered','partial'))
    files=t['runtime_identity'].get('code_sha256')
    require(isinstance(files,dict) and files and all(isinstance(h,str) and len(h)==64 for h in files.values()))
    fingerprint=hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()
    return {'paired':paired,'delivery':delivery or 'unconfirmed','code_digest':fingerprint,
            'local_digests':sorted(completed),
            'online_profile':(g['model'],g['reasoning_effort'])}


def review_receipts(rows,index):
    """Count only matched jobs. Missing evidence cannot certify a joint test."""
    if not isinstance(index,dict):
        raise ValueError('Expected a per-turn receipt index')
    seen=set()
    paired=set()
    revisions=set()
    profiles=set()
    local_digests=set()
    missing=False
    for row in rows:
        key=row['id']
        if key in index:
            ref=index[key]
            result=verify_review(row,ref)
            revisions.add(result['code_digest'])
            profiles.add(result['online_profile'])
            if len(revisions)>1:
                raise ValueError('Cannot combine different backend versions into a single acceptance result')
            local_digests.update(result['local_digests'])
            if len(profiles)>1 or len(local_digests)>1:
                raise ValueError('Cannot combine different model configurations into a single acceptance result')
            job=Path(ref['job']).name
            if job in seen:
                raise ValueError('Reused online receipt')
            seen.add(job)
            if result['paired']:
                paired.add(key)
        labels=row.get('observed',{})
        if ('corrected' in labels or 'regressed' in labels) and key not in paired:
            missing=True
    if len(seen)!=len(index):
        raise ValueError('Unexpected turn in review index')
    return {'matched_text_jobs':len(seen),'paired':len(paired),'online_profiles':sorted(profiles),
            'status':'pass' if paired and not missing else 'pending'}


def strict_report(batch,plan,*,review_index=None):
    """Never infer correctness from the transport. No automatic time exemption."""
    if not isinstance(batch,dict) or set(batch)!={'version','conditions','rows','opportunities'}:
        raise ValueError('Expected fixed version, conditions, rows and planned opportunities')
    if not all(isinstance(batch[k],str) and batch[k].strip() for k in ('version','conditions')):
        raise ValueError('Name the version and conditions')
    wanted={group+'-'+str(i+1) for group,turns in plan['turns'].items() for i in range(len(turns))}
    rows=batch['rows']
    if {r['id'] for r in rows}!=wanted or len(rows)!=len(wanted) or len(wanted)!=200:
        raise ValueError('Require one complete scheduled run')
    if any(r.get('version')!=batch['version'] or r.get('conditions')!=batch['conditions'] for r in rows):
        raise ValueError('Mixed versions or conditions')
    summary=score(rows)
    required=batch['opportunities']
    metrics={k for keys in STRICT.values() for k in keys}
    if set(required)!=metrics or any(type(v) is not int or v<0 for v in required.values()):
        raise ValueError('Provide opportunity counts for each criterion')
    if required['fully_correct']!=len(wanted) or required['recalled']<4:
        raise ValueError('Incomplete scheduled answer or recall denominator')
    def evaluate(category,key):
        label=summary[category][key]
        if not label:return 'pending'
        a=label['events'];b=label['opportunities']
        if b>required[key]:raise ValueError('Unexpected opportunity count for '+key)
        if key in ZERO and a:return 'fail'
        if b!=required[key] or label['rate'] is None:return 'pending'
        good=(a==0 if key in ZERO else a*100<=b*5 if key in ERROR_RATES
              else a*100>=b*(90 if key=='fully_correct' else 95))
        return 'pass' if good else 'fail'
    dimensions={}
    for category,keys in STRICT.items():
        outcomes={key:evaluate(category,key) for key in keys}
        status=('fail' if 'fail' in outcomes.values() else 'pending' if 'pending' in outcomes.values() else 'pass')
        dimensions[category]={'status':status,'checks':outcomes}
    linked=review_receipts(rows,review_index if review_index is not None else {})
    review=dimensions['review']
    review['receipts']=linked
    if linked['status']=='pending' and review['status']=='pass':
        review['status']='pending'
    measured=summary['service']['completion']
    complete=measured and measured['n']==len(wanted)
    if any(type(r.get('ms')) is not int or r['ms']<=0 for r in rows if r.get('ms') is not None):
        raise ValueError('Expected positive integer browser timings')
    speed=('pending' if not complete else
           'pass' if sum(r['ms'] for r in rows)<=15000*len(wanted) and measured['p90_ms']<=30000 else 'fail')
    dimensions['service']={'status':speed,'completion':measured}
    return dict(version=batch['version'],conditions=batch['conditions'],dimensions=dimensions,
                observed=summary,all_pass=all(d['status']=='pass' for d in dimensions.values()))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('runs',nargs='?',type=Path,default=Path(__file__).with_name('pilot.json'))
    parser.add_argument('--strict', action='store_true',help='Evaluate a complete predeclared run')
    parser.add_argument('--review-index',type=Path,help='Private receipt index for this run only')
    args=parser.parse_args()
    data=json.loads(args.runs.read_text(encoding='utf8'))
    if args.strict:
        plan=json.loads(Path(__file__).with_name('course.json').read_text(encoding='utf8'))
        index=json.loads(args.review_index.read_text(encoding='utf-8-sig')) if args.review_index else None
        print(json.dumps(strict_report(data,plan,review_index=index),indent=2))
    else:
        print(json.dumps([score(batch) for batch in data],indent=2))
