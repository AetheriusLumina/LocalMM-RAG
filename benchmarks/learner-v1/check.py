"""Build or check a local review sheet. No model calls or answer grading."""
from collections import Counter
from pathlib import Path
from statistics import mean, median
import argparse
import hashlib
import json
import math
import re

ROOT = Path(__file__).resolve().parent


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def load(path):
    return json.loads(path.read_text(encoding='utf8'))


def archived_timings(path, question_path, ids):
    probe = load(path)
    digest = hashlib.sha256(question_path.read_text(encoding='utf8').encode('utf8')).hexdigest()
    require(probe['questions_sha256'] == digest, 'Questions changed since archived run')
    rows = probe['rows']
    pairs = [(r['id'], r['book']) for r in rows]
    expected = [(i, b) for i in ids for b in probe['index_counts']]
    require(rows and Counter(pairs) == Counter(expected), 'Incomplete retrieval records')
    for r in rows:
        require(math.isfinite(r['seconds']) and r['seconds'] >= 0, 'Invalid time')
        for key in ('dense_count', 'bm25_count'):
            require(0 <= r[key] <= probe['index_counts'][r['book']], 'Invalid candidate count')
    print(path.name, len(rows), 'queries. Mean sequential search per turn:',
          round(sum(r['seconds'] for r in rows) / len(ids), 3))


def check_sessions(plan,root,results):
    batches=load(root/'sessions.json')
    versions=load(root/'version-hashes.json')
    labels=plan['runlabels'][-len(batches):]
    require(set(versions)=={label.removeprefix('仅本地 · ').split()[0] for label in labels},'Missing version')
    for version,files in versions.items():
        keys={'conversation.py','engine.py','rescue.py','source_review.py'}
        if int(version)>=44:keys.update({'learning.py','server.py'})
        require(set(files)==keys and all(re.fullmatch(r'[0-9a-f]{64}',v) for v in files.values()),'Bad version record')
    import runpy
    expected_report=runpy.run_path(str(ROOT/'outcomes.py'))['outcomes'](plan,batches,load(root/'context-replay.json'))
    require(expected_report==(root/'OUTCOMES.md').read_text(encoding='utf8'),'Outcome table differs')
    table=(root/'SESSIONS.md').read_text(encoding='utf8').splitlines()
    require(batches and results[-len(batches):]==batches,'Unexpected session order')
    displayed=[line for line in table if re.match(r'^\| [0-9]{3} ',line)]
    require(len(displayed)==len(batches),'Session table row count')
    for label,batch,line in zip(plan['runlabels'][-len(batches):],batches,displayed):
        times=[]
        for row in batch:
            require(set(row)=={'id','ms','backend_ms','status','backend_status','mode','can_send','image_route','citations','omitted_context','note_status','note_warning','generations'},'Unapproved session field')
            require(isinstance(row['generations'],list),'Invalid model attempts')
            for call in row['generations']:
                require(set(call)=={'ms','tokens','stop'} and call['stop'] in ('stop','length')
                        and all(type(call[k]) is int and call[k]>=0 for k in ('ms','tokens')),
                        'Unapproved model timing detail')
            require(row['note_status'] in ('not_eligible_learning_request','not_eligible_untrusted_history',
                                           'not_eligible','pending_evidence_review','saved_unverified','unavailable',
                                           'not_eligible_temporary_document'),'Unknown retention receipt')
            require((row['note_warning'] is None if row['ms'] is None else type(row['note_warning']) is bool),
                    'Missing or unsubstantiated retention notice')
            require(row['image_route'] is None or type(row['image_route']) is bool,'Invalid visual route')
            require(type(row['omitted_context']) is bool and type(row['citations']) is int and row['citations']>=0,'Invalid context or citations')
            require(row['mode'] in ('quiz','recall','study'),'Unknown study mode')
            require(row['backend_status'] in ('partial','insufficient','clarify','answered'),'Unknown backend result')
            require(type(row['backend_ms']) is int and row['backend_ms']>=0,'Invalid service time')
            if row['status'] in ('no_receipt','interrupted'):
                require(row['ms'] is None and row['can_send'] is None,'Do not impute missing observations')
            else:
                require(row['status']==row['backend_status'] and type(row['can_send']) is bool,'Invalid receipt')
                require(type(row['ms']) is int and row['ms']>0,'Invalid elapsed milliseconds')
                times.append(row['ms'])
        times.sort()
        n=len(times)
        require(n>0,'No timed observations in reported row')
        stats=[mean(times),median(times),times[math.ceil(.9*n)-1],times[-1]]
        expected=[label.removeprefix('仅本地 · '),'、'.join(dict.fromkeys(r['id'].split('-')[0] for r in batch)),
                  f'{n}/{len(batch)}',*[f'{v/1000:.3f}' for v in stats],
                  f"{sum(r['can_send'] is True for r in batch)}/{len(batch)}"]
        require([s.strip() for s in line.strip('|').split('|')]==expected,'Report disagrees with receipts: '+label)
        print(label, n, '/', len(batch), 'timed, mean seconds', expected[3])


def check_joint_gate(plan):
    """All-positive synthetic labels without private proof must remain inconclusive."""
    import runpy
    scorer=runpy.run_path(str(ROOT/'score.py'))
    keys={k for fields in scorer['STRICT'].values() for k in fields}
    negative=scorer['ERROR_RATES'] | scorer['ZERO']
    verdicts={k:[int(k not in negative),1] for k in keys}
    rows=[dict(id=group+'-'+str(i+1),ms=1,version='test',conditions='synthetic',observed=verdicts)
          for group,turns in plan['turns'].items() for i in range(len(turns))]
    batch=dict(version='test',conditions='synthetic',rows=rows,opportunities={k:len(rows) for k in keys})
    report=scorer['strict_report'](batch,plan)
    require(not report['all_pass'] and report['dimensions']['review']['status']=='pending',
            'Unverified model cooperation must not pass')


def dataset(config):
    plan = load(config)
    if config.resolve()==(ROOT/'course.json').resolve():
        check_joint_gate(plan)
    data = load(ROOT / 'situations.json')
    n = sum(len(stage[2]) for stage in data['stages'])
    d = len(data['dims'])
    seen, groups, codes, skills, keys = set(), [], set(), set(), set()
    for batch, spec in enumerate(plan['sets']):
        source = config.parent / spec['path']
        ids = []
        for g in load(source):
            key = g['id']
            require(set(g) <= {'id', 'kind', 'q', 'chapter', 'title', 'tags'}, 'Unexpected question metadata')
            require(key not in keys and g['kind'] in plan['scopes'], 'Duplicate group or missing scope')
            keys.add(key)
            labels = plan['turns'][key]
            require(g['q'] and len(g['q']) == len(labels), 'Missing turn labels')
            for i, (question, (code, dims)) in enumerate(zip(g['q'], labels), 1):
                require(question and question == question.strip() and question not in seen and not re.search(
                    r'参考答案|标准答案|评分|检索词|第\s*\d+\s*页|[A-Z]\d\d-\d|<|>', question),
                    'Check duplicate question or answer hints in ' + key)
                require(1 <= code <= n and len(set(dims)) >= 2 and all(1 <= k <= d for k in dims), 'Invalid tags')
                seen.add(question)
                ids.append(key + '-' + str(i))
                codes.add(code)
                skills.update(dims)
            groups.append({**g, 'batch': batch})
        if spec.get('probe'):
            archived_timings(config.parent / spec['probe'], source, ids)
    require(keys == set(plan['turns']) and set(plan.get('context', {})) <= keys, 'Orphaned metadata')
    require(len(codes) == n and len(skills) == d, 'Missing planned coverage')
    ops = [list(map(str.strip, row.strip('|').split('|'))) for row in
           (ROOT / 'operations.md').read_text(encoding='utf8').splitlines() if re.match(r'^\| \d+ ', row)]
    require(len(ops) == len(data['features']), 'Operation count mismatch')
    mapped = [op + [items] for op, items in zip(ops, data['features'])]
    feature_md = (ROOT.parents[1] / 'docs/release/FEATURE_MATRIX.md').read_text(encoding='utf8')
    names = {row.split('|')[1].strip() for row in feature_md.split('| 仍缺的场景')[0].splitlines()
             if row.startswith('| ') and not row.startswith(('| ---', '| 能力和入口'))}
    require(names and names <= {x for items in data['features'] for x in items}, 'Missing feature mapping')
    # References belong to the course, never to the assistant.
    by_id = {g['id']+'-'+str(i): (g['id'], row) for g in groups
             for i, row in enumerate(plan['turns'][g['id']],1)}
    for code in codes:
        require(len({k for k,(s,_) in by_id.values() if s == code}) >= 3, 'Too few groups per learning situation')
    actions = {row[0] for row in ops}
    for dim in skills:
        labels = [x[1] for x in plan['checks'] if x[0] == dim]
        require(len(set(labels)) >= 2 and len(labels) == len(set(labels)), 'Insufficient independent functions')
    for dim, name, cases, method, rule, tasks in plan['checks']:
        require(dim in skills and name and method and rule and tasks and set(tasks) <= actions, 'Bad function mapping')
        require(len({by_id[q][0] for q in cases}) >= 3 and all(dim in by_id[q][1][1] for q in cases), name)
    for name, cases, method in plan['behaviors']:
        require(method and name and len({by_id[q][0] for q in cases}) >= 3, name)
    require(set(plan.get('interventions',{})) <= set(by_id), 'Unknown variation')
    print(len(plan['checks']), 'function checks,', len(plan['behaviors']), 'interaction types')
    print(len(groups), 'groups,', len(seen), 'turns,', n, 'situations,', d, 'metrics,',
          len(ops), 'operations,', len(names), 'matrix entries. No answers graded.')
    results = load(config.parent / plan['runfile']) if plan.get('runfile') else []
    if plan.get('full_probe'):
        probe=load(config.parent / plan['full_probe'])
        question_hashes=[hashlib.sha256((config.parent/s['path']).read_text(encoding='utf8').encode()).hexdigest() for s in plan['sets']]
        require(probe['question_sha256']==question_hashes,'Different question version')
        rows=probe['rows']
        books=set(plan.get('probe_scopes',[]))
        require(books and set(probe['index_counts'])==books, 'Missing book index')
        expected=Counter((i,k) for i in by_id for k in books)
        require(Counter((r['number'],r['book']) for r in rows)==expected,'Missing search trial')
        for row in rows:
            require(set(row)=={'number','book','seconds','dense_count','bm25_count','intersect'},'Unexpected search field')
            require(math.isfinite(row['seconds']) and row['seconds']>=0,'Invalid probe time')
            for key in ['dense_count','bm25_count']:
                require(0<=row['intersect']<=row[key]<=min(50,probe['index_counts'][row['book']]),'Invalid candidate counts')
        print(len(rows),'separate searches. Mean total seconds:',round(sum(r['seconds'] for r in rows)/len(by_id),3))
    for file in plan.get('more_runs',[]):
        results.extend(load(config.parent/file))
    require(len(results)==len(plan.get('runlabels',[])), 'Mismatch between batches and labels')
    if plan.get('scheduled'):
        require(len(plan['scheduled'])==len(results),'Missing batch schedule')
        for batch,scheduled in zip(results,plan['scheduled']):
            require([row['id'] for row in batch]==scheduled,'A turn was dropped, reordered or relabelled')
    for batch in results:
        ids=[r['id'] for r in batch]
        require(ids and len(set(ids))==len(ids) and set(ids)<=set(by_id),'Orphan or duplicate run')
        require(all(set(r) <= {'id','ms','backend_ms','status','local_attempts','image_route','read_image','load_ms','anchor_top5','protected_rewrite','withheld_history','citations','observed','comment','core_met','requested_model','actual_model','effort','backend_http','page_images','backend_status','mode','can_send','omitted_context','note_status','note_warning','generations'} for r in batch),'Unexpected result detail')
    require(set(plan['note_observations']) <= set(by_id),'Unrecognised note scenario')
    check_sessions(plan,config.parent,results)
    # Append new runs for display only. Keep old sessions and denominators immutable.
    if config.resolve()==(ROOT/'course.json').resolve() and (ROOT/'followups.json').exists():
        supplement=load(ROOT/'followups.json')
        plan=dict(plan,runlabels=list(plan['runlabels']))
        results=list(results)
        for trial in supplement:
            shown=[]
            for item in trial['rows']:
                if item['event']=='blocked_before_send':
                    continue
                require(item['id'] in by_id, 'Unexpected follow-up id')
                state={'unavailable':'service_error','monitor_failed':'no_receipt'}.get(item['event'],item.get('state'))
                shown.append(dict(id=item['id'],ms=item['ms'],status=state))
            if shown:
                results.append(shown)
                plan['runlabels'].append(trial['batch']+' · 后端 '+trial['backend']+' / 网页 '+trial['web'])
        plan['runnote']='初试与后续实测按批次分开，含失败和降级。上传后被拦截、未发给问答服务的轮次单列在增量报告。首次匹配文字的统计、部分内容初审和失败分析见增量报告，尚未独立判分。'
    played = {r['id'] for batch in results for r in batch}
    print(len(played), 'distinct questions with a response or a recorded failure,',len(by_id)-len(played),'without a trial')
    for dim in sorted(skills):
        scheduled = {key for key,(_,(_,dims)) in by_id.items() if dim in dims}
        label=('question coverage only in this sheet. See JOINT.md for verified review counts' if str(dim)=='7'
               else 'planned turns attempted, no grade implied')
        print(dim, len(played & scheduled), '/', len(scheduled), label)
    return dict(plan=plan, groups=groups, stages=data['stages'], dims=data['dims'], operations=mapped, results=results)


def check_review_counts(path):
    """Check public totals only. Private transcripts and model receipts remain local."""
    body=path.read_text(encoding='utf8')
    section=body.split('## 本机与在线各做了多少轮\n',1)[1].split('\n## ',1)[0]
    rows=[s.strip('|').split('|') for s in section.splitlines() if re.match(r'^\|\s*\d',s)]
    seen=set()
    require(bool(rows),'Missing joint evaluation table')
    print('JOINT.md 另表核对公开数字之间的关系，不重新调用模型，不复验本机私有回执。')
    for fields in rows:
        require(len(fields)==8 and all(s.strip().isdigit() for s in fields),'Unexpected review columns')
        version,n,online,local,direct,paired,failed,other=map(int,fields)
        require(version not in seen and n>0 and n==online+failed+other and online==local+direct
                and paired<=local,'Inconsistent joint counts for '+str(version))
        seen.add(version)
        print(f'{version:03d} 共 {n} 轮，有在线回执 {online}，其中先调用本地主回答 {local}，直接在线 {direct}，可对照前后稿 {paired}。')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--course', type=Path, default=ROOT / 'course.json')
    parser.add_argument('--page', type=Path, default=ROOT / 'index.html')
    parser.add_argument('--build', action='store_true', help='Update the selected local HTML page')
    args = parser.parse_args()
    content = dataset(args.course)
    check_review_counts(ROOT/'JOINT.md')
    template = (ROOT / 'index.html').read_text(encoding='utf8')
    start = '<script type="application/json" id="sheet">'
    before, rest = template.split(start)
    after = rest.split('</script>', 1)[1]
    raw = json.dumps(content, ensure_ascii=False, separators=(',', ':')).replace('<', r'\u003c')
    page = before + start + raw + '</script>' + after
    if args.build:
        args.page.write_text(page, encoding='utf8', newline='\n')
    require(page == args.page.read_text(encoding='utf8'), 'Review page differs. Use --build after checking the edits.')


if __name__ == '__main__':
    main()
