"""Recalculate the new product trials separately from the original 21 batches."""
from pathlib import Path
from statistics import mean, median
from math import ceil
import json

ROOT = Path(__file__).resolve().parent
def read(f):
    return json.loads((ROOT/f).read_text(encoding='utf8'))

def require(ok,detail):
    if not ok:
        raise ValueError(detail)

def cycle_timing(trials, plan, groups, backend="069"):
    """Report only the preassigned, consecutive local browser cohort."""
    require(backend in ('069','074'), 'unknown cohort')
    sequence = [f'cycle{backend}g{n:02d}' for n in range(1, 41)]
    marked = [b for b in trials if b['batch'] in sequence]
    if not marked:
        return []
    require([b['batch'] for b in marked] == sequence, 'incomplete scheduled group order')
    records = []
    for i, batch in enumerate(marked, 1):
        require(batch['backend'] == backend and batch['web'] == '047', 'mixed runtime')
        key = f'W{i:02d}'
        rows = batch['rows']
        require([r['id'] for r in rows] == [key + '-' + str(k) for k in range(1, 6)], 'missing or duplicate turn')
        records.extend(rows)
    require(len(records) == 200, 'whole run')
    measured = [r for r in records if r.get('ms') is not None]
    received = [r for r in records if r['event'] == 'received']
    good = (sum(r['ms'] for r in measured) <= 15000 * len(measured)
            and sum(r['ms'] <= 30000 for r in measured) * 10 >= len(measured) * 9)
    result = '计时不完整，暂不判定' if len(measured) != len(records) else ('达到时间目标' if good else '未达到时间目标')
    def line(label, subset):
        ms = sorted(r['ms'] for r in subset if r.get('ms') is not None)
        stats = (mean(ms), median(ms), ms[ceil(.9*len(ms))-1], max(ms)) if ms else ()
        text = ' | '.join(f'{s / 1000:.3f}' for s in stats) or '— | — | — | —'
        return f'| {label} | {len(ms)}/{len(subset)} | {text} |'
    def number(field):
        return sum(r.get(field) is True for r in records)
    def subset(func):
        return [r for r in records if func(r)]
    lines = ['', f'### {backend} 单版全卷等待时间', '',
             '按固定顺序从第一场跑到第四十场，每场另开会话并连续问五轮。使用同一本机测试账号，保留已有笔记。'
             f'独立网页 047，后端 {backend}，每次发问关闭在线复核。开始前重启后端，模型服务沿用原环境。'
             '不包含网页打开、登录或发送前上传文件的时间。第一轮和较慢的请求均保留。', '',
             f'共 200 轮，其中 {len(received)} 轮取到网页答复，有 {len(measured)} 轮记录到可再次操作的时刻。'
             f'计时判断为**{result}**。平均目标为 15 秒，九成请求应在 30 秒内完成。'
             '没有使用时间例外。澄清、待复核和证据不足的答复也计时。这里不能判断内容准确率。', '',
             '| 分组 | 计时数 / 计划数 | 平均秒数 | 中位秒数 | P90 秒数 | 最慢秒数 |',
             '|---|---:|---:|---:|---:|---:|', line('全卷', records),
             line('后端重启后的第一轮', records[:1]),
             line('同一服务其余各轮', records[1:]),
             line('每场第一问', records[::5]),
             line('每场后四轮', [r for i,r in enumerate(records) if i%5]),
             line('两本资料起始范围', subset(lambda r: groups[r['id'].split('-')[0]]['kind']=='X')),
             line('单本资料起始范围', subset(lambda r: groups[r['id'].split('-')[0]]['kind']!='X')),
             line('无图片输入的请求', subset(lambda r:not any(r.get(k) for k in ('image_input','page_input','figure_input')))),
             line('模型输入包含上传图', subset(lambda r:r.get('image_input'))),
             line('模型输入包含教材整页', subset(lambda r:r.get('page_input'))), '',
             f'在 15 秒以内完成 {sum(r["ms"]<=15000 for r in measured)}/{len(records)} 轮，'
             f'在 30 秒以内完成 {sum(r["ms"]<=30000 for r in measured)}/{len(records)} 轮。'
             '只重启隔离后端，没有主动卸载模型。同一服务后续请求也可能重新加载模型。无图片输入一组包含澄清和查找笔记。','',
             f'本轮有 {number("text_review")} 次文字证据检查建议复核，{number("excerpt_saved")} 次保存教材摘录，'
             f'{number("excerpt_indexed")} 次摘录进入索引。索引建立不能代替后续自动找回。'
             '按起始范围分组保留了会话中的切换，按模型实际收到的图片另计。各行有重叠，不能相加。', '',
             '以下按题册预先标注的九个维度分组。维度可以重叠。时长包含整次提问，不代表某个模块自身的执行时间。', '',
             '| 所涉及的维度 | 计时数 / 计划数 | 平均秒数 | 中位秒数 | P90 秒数 | 最慢秒数 |',
             '|---|---:|---:|---:|---:|---:|']
    dimensions = ('资料解析与读图','检索和证据','引用与来源','回答与推理','缺证与纠错','多轮教学','本地与在线协作','笔记与记忆','等待与稳定性')
    for d, name in enumerate(dimensions, 1):
        group = []
        for r in records:
            g, n = r['id'].split('-')
            if d in plan['turns'][g][int(n)-1][1]:
                group.append(r)
        lines.append(line(name, group))
    return lines


def summarize():
    plan=read('course.json')
    groups={g['id']:g for f in plan['sets'] for g in read(f['path'])}
    known={g+'-'+str(n+1) for g in groups for n in range(len(groups[g]['q']))}
    covered=set(sum(plan['scheduled'],[]))
    initial=len(covered)
    trials=read('followups.json')
    keys=set()
    output=[]
    versions={}
    attempts=timed=blocked=0
    for batch in trials:
        require(set(batch)=={'batch','backend','web','rows'},'batch fields')
        name=batch['batch']
        require(name.isalnum() and name.isascii() and len(name)<=22 and name not in keys,'batch key')
        keys.add(name)
        require(batch['backend'].isdigit() and batch['web'].isdigit(),'version')
        rows=batch['rows']
        require(bool(rows),'empty batch')
        times=[]
        for step,row in enumerate(rows,1):
            key=row['id']
            require(key in known and key==rows[0]['id'].split('-')[0]+'-'+str(step),'order')
            event=row['event']
            if event=='blocked_before_send':
                require(set(row)=={'id','event'},'unexpected measurement')
                blocked+=1
                continue
            require(event in {'received','unavailable','monitor_failed'},'status')
            attempts+=1
            covered.add(key)
            required={'id','event','ms','backend_ms'}
            versions.setdefault((batch['backend'],batch['web']),[]).append(row)
            if row['backend_ms'] is not None:
                required.update({'state','guide_used','draft_link','note_saved','page_input','image_input',
                                 'excerpt_saved','excerpt_indexed','prefix_ms','figure_input','text_review','online_suppressed'})
                require(not row['excerpt_saved'] or row['note_saved'],'excerpt without note')
                require(not row['excerpt_indexed'] or row['excerpt_saved'],'index without excerpt')
                first=row['prefix_ms']
                require(first is None or (event=='received' and type(first) is int and type(row['ms']) is int
                                          and 0<first<=row['ms']),'visible text timing')
                if 'temp_selected' in row:
                    required.update({'temp_selected','temp_in_answer_input','temp_cited'})
                    require(not row['temp_in_answer_input'] or row['temp_selected'],'document linkage')
                require(row['state'] in {'partial','clarify','answered','insufficient','degraded'},'unknown status')
                require(type(row['backend_ms']) is int and row['backend_ms']>=0,'backend timing')
                require(all(type(row[k]) is bool for k in required-{'id','event','ms','backend_ms','state','prefix_ms'}),'boolean')
            else:
                require(event=='unavailable','missing backend')
            require(set(row)==required,'unapproved field')
            if row['ms'] is None:
                require(event=='monitor_failed','missing timing')
            else:
                require(type(row['ms']) is int and row['ms']>0 and event!='monitor_failed','elapsed time')
                times.append(row['ms'])
                timed+=1
        times.sort()
        n=len(times)
        stats=[mean(times),median(times),times[ceil(.9*n)-1],max(times)] if n else []
        stats=' | '.join(f'{value/1000:.3f}' for value in stats) if stats else '— | — | — | —'
        counts=[sum(bool(r.get(k)) for r in rows) for k in ('guide_used','image_input','page_input','temp_in_answer_input','figure_input')]
        output.append('| '+name+' | '+batch['backend']+' / '+batch['web']+' | '+rows[0]['id'].split('-')[0]+
                      f' | {n}/{sum("ms" in r for r in rows)} | '+stats+' | '+' / '.join(map(str,counts))+' |')
    require(covered<=known,'unknown question')
    summary=['','### 按版本汇总本次追加试验','',
             '| 后端 / 网页 | 发送 | 等待有计时 | 平均等待（秒） | P90（秒） | 网页不可用 | 匹配文字样本 | 首次匹配均值（秒） | 教材摘录保存 / 已建索引 |',
             '|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for (backend,web),records in versions.items():
        elapsed=sorted(r['ms'] for r in records if r['ms'] is not None)
        first=[r['prefix_ms'] for r in records if r.get('prefix_ms') is not None]
        unavailable=sum(r['event']=='unavailable' for r in records)
        saved=sum(r.get('excerpt_saved',False) for r in records)
        indexed=sum(r.get('excerpt_indexed',False) for r in records)
        values=(f'{mean(elapsed)/1000:.3f} | {elapsed[ceil(.9*len(elapsed))-1]/1000:.3f}' if elapsed else '— | —')
        earliest=f'{mean(first)/1000:.3f}' if first else '—'
        summary.append(f'| {backend} / {web} | {len(records)} | {len(elapsed)} | {values} | {unavailable} | {len(first)} | {earliest} | {saved} / {indexed} |')
    primary=[r for b in trials if b['backend']=='056' and b['web']=='047' and b['batch']!='full056'
             for r in b['rows'] if r['event']!='blocked_before_send']
    if primary:
        require(len(set(r['id'] for r in primary))==len(primary),'repeated question in primary run')
        times=sorted(r['ms'] for r in primary if r.get('ms') is not None)
        recorded=[r for r in primary if r.get('backend_ms') is not None]
        summary.extend(['','### 同一版本的主测与补充对照','',
            f'后端 056、网页 047 共试答 {len(primary)}/{len(known)} 轮不同问题，包含服务重启和模型加载。'
            '另开会话追加的完整笔记对照 full056 只计入上表发送总数，下面按每轮一次统计。'])
        if times:
            summary.extend(['',f'网页取到 {len(times)} 次计时。平均 {mean(times)/1000:.3f} 秒，中位数 {median(times)/1000:.3f} 秒，'
                f'90% 在 {times[ceil(.9*len(times))-1]/1000:.3f} 秒内结束，最长 {max(times)/1000:.3f} 秒。'
                f'网页不可用 {sum(r["event"]=="unavailable" for r in primary)} 次，计时缺失 {len(primary)-len(times)} 次。'])
        summary.extend(['',f'能和后端对上的有 {len(recorded)} 次。其中 {sum(r["text_review"] for r in recorded)} 次文字证据检查提出复核，'
            f'{sum(r["online_suppressed"] for r in recorded)} 次有在线分支关闭记录，二者有重叠。全程只在本机处理。'
            '速度包含澄清和无法作答。程序状态及复核触发情况不能换算成答题正确率。'])
    for backend in ('069', '074'):
        summary.extend(cycle_timing(trials, plan, groups, backend))
    output.extend(summary)
    return (f'此前试答 {initial} 轮，本次累计试答 {len(covered)}/{len(known)} 轮。'
            f'增量发送 {attempts} 次，{timed} 次有网页计时，另有 {blocked} 次在发送前被拦截。'
            '\n\n| 批次 | 后端 / 网页 | 题组 | 有计时 / 发送 | 均值（秒） | 中位数 | P90 | 最长 | 教学策略 / 上传图 / 原页 / 临时文档 / 教材局部图 |\n'
            '|---|---|---|---:|---:|---:|---:|---:|---:|\n'+'\n'.join(output)+'\n')

if __name__=='__main__':
    report=summarize()
    require(report in (ROOT/'FOLLOWUPS.md').read_text(encoding='utf8'),'summary differs from source data')
    print(report)
