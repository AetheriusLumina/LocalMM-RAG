"""Recount browser receipts and backend decisions without evaluating the science."""
from collections import Counter
from pathlib import Path
import json, math
from statistics import mean

ROOT = Path(__file__).resolve().parent


def context_report(sessions, replay):
    if len(sessions) != len(replay):
        raise ValueError('Unexpected replay count')
    for batch, rows in zip(sessions, replay):
        expected = [row for row in batch if not row['id'].endswith('-1')]
        if [row['id'] for row in expected] != [row['id'] for row in rows]:
            raise ValueError('Follow-up order mismatch')
        for source, row in zip(expected, rows):
            if set(row) != {'id', 'empty_sent', 'empty_previous', 'empty_candidate',
                            'after_clarification_or_insufficient', 'question_only'}:
                raise ValueError('Unexpected replay fields')
            for k, value in row.items():
                if k == 'id' or (k in ('question_only', 'empty_sent') and value is None):
                    continue
                if type(value) is not bool:
                    raise ValueError('Invalid replay marker')
            if row['empty_sent'] is not None and row['empty_sent'] != source['omitted_context']:
                raise ValueError('Inconsistent observation')
            if row['after_clarification_or_insufficient'] != (row['question_only'] is not None):
                raise ValueError('Missing isolation outcome')
    rows = [r for b in replay for r in b]
    actual = [r['empty_sent'] for r in rows if r['empty_sent'] is not None]
    isolated = [r['question_only'] for r in rows if r['question_only'] is not None]
    old = sum(r['empty_previous'] for r in rows)
    new = sum(r['empty_candidate'] for r in rows)
    return [
        '## 追问时，上一轮问题去哪了',
        '',
        f'这些批次共有 {len(rows)} 次追问。实际后端记录中，{sum(actual)}/{len(actual)} 次收到的历史为空且有消息被省略。另有 {len(rows)-len(actual)} 次缺少该项记录。',
        '',
        '初学者常会补充一个条件。如果上轮缺材料，旧页面会把学生的问题和那次答复一起丢掉。候选页面保留学生原问，用固定占位文字代替未核实的答复，仅供识别指代。被取消或失败的消息仍排除，历史内容不能充当原文依据。',
        '',
        '我们取同一批实际输入、后端答复及其状态，按页面协议重建终止标记。逐次把本场前文交给修改前后两份 buildConversationContext 函数，不发起模型调用。受限于不能公开个人对话，只提供[逐轮判断值](context-replay.json)，读者可复算统计。',
        '',
        f'- 回放中历史为空且发生省略的次数，修改前为 {old}/{len(rows)}，修改后为 {new}/{len(rows)}。',
        f'- 紧接在澄清或依据不足后的追问中，{sum(isolated)}/{len(isolated)} 次既保留了上一轮原问，又用占位文字隔离了不可靠的回复。',
        '',
        '回放检查范围只到前端组装消息为止。真实网页本轮仍使用 006。重建标记与实际页面内容可能有差异，未证明新前端已部署、模型理解了指代或答案变得正确。',
        '',
    ]


def timings(labels, batches):
    by_version = {}
    for label, batch in zip(labels, batches):
        key = label.removeprefix('仅本地 · ').split()[0]
        by_version.setdefault(key, []).extend(batch)
    report = [
        '## 平均等多久',
        '',
        '按后端版本合并同一套网页计时。逐条相加再除以有回执的次数，不对各批均值再平均。相同问题重发时，每次实际等待分别计入。失去网页计时的轮次只计入请求总数。不同版本的题量、难度和模型冷热状态不同，不能据此估算提速比例。',
        '',
        '| 版本 | 有计时 / 已发 | 平均秒 | P90 秒 | 最长秒 | 有内容或待核的次数与平均秒 | 澄清或不足的次数与平均秒 |',
        '| --- | ---: | ---: | ---: | ---: | ---: | ---: |',
    ]
    for version, rows in by_version.items():
        values = sorted(r['ms'] for r in rows if r['ms'] is not None)
        groups = []
        for statuses in (('answered', 'partial'), ('clarify', 'insufficient')):
            timed = [r['ms'] for r in rows if r['status'] in statuses and r['ms'] is not None]
            groups.append(f'{len(timed)} 次，{mean(timed)/1000:.3f}' if timed else '未测')
        n = len(values)
        report.append(f'| {version} | {n}/{len(rows)} | {mean(values)/1000:.3f} | '
                      f'{values[math.ceil(.9*n)-1]/1000:.3f} | {values[-1]/1000:.3f} | '
                      f'{groups[0]} | {groups[1]} |')
    return report + [
        '',
        '快速提示资料不足也会拉低平均等待。内容和待核草稿合并只用于观察计时差异，均未据此判为正确。分题计时与具体条件见[网页复测](SESSIONS.md)。',
        '',
    ]


def generation_report(labels, batches):
    report = [
        '## 哪些请求触及了本地输出长度限制',
        '',
        '只列出主答复生成记录中至少一次以 length 结束的请求。每次耗时取生成调用的实测时间。模型输出计数采用服务返回的 token 数，不等同于中文字数。上下文消歧、检索和网页加载不在这个分项里。',
        '',
        '| 版本 | 轮次 | 各次生成耗时与结束原因 | 后端合计秒 | 网页秒 |',
        '| --- | --- | --- | ---: | ---: |',
    ]
    for label, batch in zip(labels, batches):
        for row in batch:
            if not any(a['stop']=='length' for a in row['generations']):
                continue
            calls = '，'.join(f"{a['ms']/1000:.3f} 秒 / {a['tokens']} / {a['stop']}" for a in row['generations'])
            browser = '无回执' if row['ms'] is None else f"{row['ms']/1000:.3f}"
            report.append(f"| {label.removeprefix('仅本地 · ').split()[0]} | {row['id']} | {calls} | {row['backend_ms']/1000:.3f} | {browser} |")
    return report + [
        '',
        'stop 表示生成结束，仍要检查内容。length 表示输出已达到上限。首轮触及限制后再次生成，会继续占用用户等待时间。后端与网页的计时区间相互重叠，不可相加。',
        '',
    ]


def note_report(labels, batches, note_turns):
    report = [
        '## 发出整理请求后，有没有写入笔记库',
        '',
        '按题面回看复习卡、对照笔记和整理错题等请求。请求整理文字不一定要求永久保存，此处只查实际写入和页面提示，不算记忆正确率。逐轮用本机内部标识对应后端保存回执与网页正文，分享文件仅保留状态。',
        '',
        '| 版本 | 轮次 | 保存回执 | 看到新增的未保存提示 |',
        '| --- | --- | --- | --- |',
    ]
    meanings = {'not_eligible_untrusted_history': '历史来源未确认，未写入',
                'not_eligible_learning_request': '练习或回忆，未写入',
                'not_eligible': '未满足保存条件', 'pending_evidence_review': '等待证据复核',
                'saved_unverified': '已存待核草稿', 'unavailable': '记录失败',
                'not_eligible_temporary_document': '本场临时资料，未写入'}
    for label, batch in zip(labels, batches):
        for row in batch:
            if row['id'] in note_turns:
                notice = {True: '是', False: '否', None: '无回执'}[row['note_warning']]
                report.append('| '+label.removeprefix('仅本地 · ').split()[0]+' | '+row['id']+
                              ' | '+meanings[row['note_status']]+' | '+notice+' |')
    return report + [
        '',
        '提示列只检查页面是否明确出现新增的“本轮未保存到笔记库”这句话。旧版本没有这句提示，不排除还有其他说明。实际写入以保存回执为准。有提示仍需验证什么时候能保存、换场后能否找回、纠错与撤回能否生效。',
        '',
    ]


def outcomes(plan, batches, replay):
    labels = plan['runlabels'][-len(batches):]
    order = plan['scheduled'][-len(batches):]
    if not batches or len(labels) != len(batches) or len(order) != len(batches):
        raise ValueError('Missing run or label')
    report = [
        '# 每一批收到的是什么',
        '',
        '[网页等待和复测](SESSIONS.md) · [逐轮数据](sessions.json) · [评分定义](METRICS.md)',
        '',
        '下表只涉及同一轮仅本地的网页实验。每行从左到右，前四个状态按后端处理记录互斥计数，包含浏览器漏收或检查中断的请求。出题也能得到“给出内容”状态。右侧几项反映程序做过什么，与左侧状态可以重叠。',
        '',
        '| 版本与任务 | 给出内容 | 待核草稿 | 依据不足 | 请澄清 | 已发 | 网页收到 | 需读图 | 承接时历史为空 | 有引用编号 |',
        '| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |',
    ]
    for label, batch, expected in zip(labels, batches, order):
        if [r['id'] for r in batch] != expected or len(set(expected)) != len(batch):
            raise ValueError('Dropped or reordered request')
        counts = Counter(r['backend_status'] for r in batch)
        status = [counts[k] for k in ('answered', 'partial', 'insufficient', 'clarify')]
        if sum(status) != len(batch):
            raise ValueError('Unknown backend decision')
        cells = status + [
            len(batch),
            sum(r['ms'] is not None for r in batch),
            sum(r['image_route'] is True for r in batch),
            sum(r['omitted_context'] for r in batch),
            sum(r['citations'] > 0 for r in batch),
        ]
        report.append('| ' + label.removeprefix('仅本地 · ') + ' | ' + ' | '.join(map(str, cells)) + ' |')
    attempted = {key for series in plan['scheduled'] for key in series}
    asked = {r['id'] for b in batches for r in b}
    report.extend([
        '',
        f'仅上表各批次共有 {sum(map(len,batches))} 条请求，按原题去重为 {len(asked)} 轮。连同题册中其余试答和后端专项，去重后共尝试 {len(attempted)} 轮。检索单测不计入这个数。',
        '',
        '- **需读图** 统计程序判定需要视觉材料的次数。未运行到这一步的记为缺失。判断是否确实需要原图，仍要对照原问题和原页。',
        '- **承接时历史为空** 统计存在省略记录、实际可用消息为空的轮次。它能帮助定位追问时上下文丢失的问题。用户主动换场时没有省略记录，不计入。',
        '- **有引用编号** 表示回答携带至少一个证据编号。待核草稿也可能有编号。引用能否逐条支撑结论需要人工核对。',
        '',
        '这些计数不能说明科学正确率。要计算完整答对比例，还要核对原文、必要条件和实际交付，给每个应评轮次单独标注。无回执的请求保留在相应批次，不从验收分母中删除。',
        '',
        '在此目录运行 `python -I -B outcomes.py` 可重新计算本页。无需下载原教材、模型或个人数据。',
    ])
    return '\n'.join(report[:-1] + timings(labels,batches) + generation_report(labels,batches) + note_report(labels,batches,plan["note_observations"]) + context_report(batches, replay) + report[-1:]) + '\n'


if __name__ == '__main__':
    def load(name):
        return json.loads((ROOT / name).read_text(encoding='utf-8'))
    result = outcomes(load('course.json'), load('sessions.json'), load('context-replay.json'))
    if result != (ROOT / 'OUTCOMES.md').read_text(encoding='utf-8'):
        raise SystemExit('Report and session records differ')
    print(result)
