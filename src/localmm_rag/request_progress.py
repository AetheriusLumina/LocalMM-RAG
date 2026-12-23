"""Bounded process-local observations, never model instructions or truth scores."""
import threading
import time

STAGES=frozenset(('waiting','preparing','context','retrieving','local_answer','preparing_sources',
    'online_review','public_lookup','delivering'))

class RequestProgress:
    def __init__(self,clock=time.monotonic):
        self.clock=clock;self.started=clock();self.stage='waiting';self.revision=0;self.draft=None
        self.closed=False;self.lock=threading.Lock()

    def update(self,stage,draft=None):
        # Optional observations must never turn a valid answer into a failure.
        if stage not in STAGES:return False
        if draft is not None and (not isinstance(draft,dict) or set(draft)!={'kind','text'}
          or draft.get('kind')!='unverified_local_draft' or not isinstance(draft.get('text'),str)
          or not draft['text'].strip() or len(draft['text'])>16000):return False
        with self.lock:
            if self.closed:return False
            self.stage=stage;self.revision+=1
            if draft is not None:self.draft=dict(draft)
            return True

    def close(self):
        with self.lock:
            self.closed=True;self.draft=None;self.revision+=1

    def snapshot(self,state):
        with self.lock:
            terminal=state in ('completed','cancelled','cancel_requested')
            return {'state':state,'revision':self.revision,
              'stage':('stopping' if state=='cancel_requested' else 'finished') if terminal else self.stage,
              'elapsed_seconds':min(86400,max(0,int(self.clock()-self.started))),
              'partial_draft':dict(self.draft) if self.draft and not terminal else None}

def local_draft_preview(answer,evidence,source_line):
    """Only labelled canonical partial prose plus its actual cited source links.

    Citation syntax is not a scientific certificate; keep that limitation in
    the displayed text, and never publish uncited E/P excerpts or raw traces.
    """
    if not isinstance(answer,dict) or answer.get('status')!='partial' or not answer.get('evidence_ids'):return None
    known={e['id']:e for e in evidence};ids=answer['evidence_ids']
    if any(i not in known for i in ids):return None
    try:links=[source_line(known[i]) for i in ids]
    except (ValueError,KeyError,OSError):return None
    text=answer.get('answer')
    if not isinstance(text,str) or not text.strip():return None
    text='本地文字草稿（待核验，可能仍有条件或推断错误；最终答复会替换此内容）\n\n'+text+'\n\n来源原页（尚未完成原图核验）：\n'+'\n'.join(links)
    return {'kind':'unverified_local_draft','text':text} if len(text)<=16000 else None
