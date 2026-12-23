"""Read only visible Codex picker metadata, never credentials or inference data."""
from datetime import datetime,timezone
import copy
import json
from pathlib import Path
import queue
import re
import subprocess
import threading
import time
import uuid
from .indexing import write_json, remaining_timeout
from .runtime_process import linux_path

DEFAULT_CHOICE={'model':'gpt-6.1-sol','reasoning_effort':'medium'}


def choice_shape(choice):
    """Bound request fields before they can become command arguments."""
    if not isinstance(choice,dict) or set(choice)!={'model','reasoning_effort'}:
        raise ValueError('Expected both Codex model and reasoning_effort')
    for key,limit in [('model',100),('reasoning_effort',32)]:
        value=choice[key]
        if not isinstance(value,str) or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,'+str(limit-1)+'}',value):
            raise ValueError('Invalid Codex choice')
    return dict(choice)


class CodexCatalog:
    def __init__(self,work_root,ttl=300,timeout=25,*,runtime=None):
        self.root=Path(work_root)
        self.runtime=runtime
        self.ttl=ttl;self.timeout=timeout
        self._cached=None;self._expires=0
        self._lock=threading.Lock()
        self._limits_lock=threading.Lock()
        self._limits_cached=None;self._limits_expires=0

    def read_limits(self):
        # Shares the exact authenticated backend, starts no thread/inference.
        from .service_limits import codex_limits
        # Reserve process cleanup time below the 30s UI proxy timeout. Provider
        # I/O failure still displays unavailable; this is not an inference call.
        budget = min(self.timeout, 18)
        deadline = time.monotonic() + budget
        if not self._limits_lock.acquire(timeout=remaining_timeout(deadline, maximum=budget)):
            raise TimeoutError('Codex quota cache is busy')
        try:
            if self._limits_cached is not None and time.monotonic()<self._limits_expires:
                return copy.deepcopy(self._limits_cached)
            result=codex_limits(self._fetch(method='account/rateLimits/read',
                timeout=remaining_timeout(deadline, maximum=budget)))
            result['updated_at']=datetime.now(timezone.utc).isoformat()
            self._limits_cached=result;self._limits_expires=time.monotonic()+60
            return copy.deepcopy(result)
        finally:
            self._limits_lock.release()

    def get(self, *, deadline=None):
        # One fetch at a time. Expired data is never silently presented as fresh.
        budget = remaining_timeout(deadline, maximum=self.timeout)
        if not self._lock.acquire(timeout=budget):
            raise TimeoutError('Codex model catalog is busy')
        try:
            if self._cached is not None and time.monotonic()<self._expires:
                return copy.deepcopy(self._cached)
            raw=self._fetch() if deadline is None else self._fetch(timeout=remaining_timeout(deadline, maximum=self.timeout))
            models=[]
            for row in raw.get('data',[]):
                if row.get('hidden',False):continue
                model=row.get('model');options=row.get('supportedReasoningEfforts')
                if not isinstance(model,str) or not isinstance(options,list) or not options:
                    raise RuntimeError('Incomplete Codex model metadata')
                efforts=[]
                for item in options:
                    effort=item.get('reasoningEffort')
                    choice_shape({'model':model,'reasoning_effort':effort})
                    efforts.append({'reasoningEffort':effort,'description':str(item.get('description',''))})
                default=row.get('defaultReasoningEffort')
                if default not in [e['reasoningEffort'] for e in efforts]:
                    raise RuntimeError('Codex model default is unsupported')
                # Whitelist metadata. No account data, hidden models or raw cache.
                models.append({'id':str(row.get('id',model)),'model':model,
                    'displayName':str(row.get('displayName',model)),
                    'defaultReasoningEffort':default,'supportedReasoningEfforts':efforts,
                    'inputModalities':[m for m in row.get('inputModalities',[]) if m in ('text','image')],
                    'isDefault':bool(row.get('isDefault',False))})
            if not models:raise RuntimeError('Codex returned no visible selectable models')
            defaults=dict(DEFAULT_CHOICE)
            if self.runtime is not None or not any(m['model']==defaults['model'] and defaults['reasoning_effort'] in
                       [e['reasoningEffort'] for e in m['supportedReasoningEfforts']] for m in models):
                model=next((m for m in models if m['isDefault']),models[0])
                defaults={'model':model['model'],'reasoning_effort':model['defaultReasoningEffort']}
            result={'source':'codex_app_server','fetched_at':datetime.now(timezone.utc).isoformat(),
                    'data':models,'defaults':defaults,'inference_verified':False}
            self._cached=result;self._expires=time.monotonic()+self.ttl
            return copy.deepcopy(result)
        finally:
            self._lock.release()

    def resolve(self,choice):
        if choice is None:return None  # Legacy query-only requests remain valid.
        choice=choice_shape(choice)
        for model in self.get()['data']:
            if model['model']==choice['model']:
                if choice['reasoning_effort'] in [e['reasoningEffort'] for e in model['supportedReasoningEfforts']]:
                    return choice
                raise ValueError('该Codex模型不支持所选思考强度，请重新选择。')
        raise ValueError('Codex模型目录中没有所选模型，请刷新后重新选择。')

    def _command(self,directory,timeout):
        if self.runtime is not None:
            return self.runtime.command(directory, timeout, 'app-server', '--listen', 'stdio://')
        # Compatibility mode uses the caller's selected root, never the developer's drive.
        root=linux_path(self.root).rstrip('/')
        return ['wsl.exe','-d','archlinux','--cd',root,'--','/usr/bin/env',
            'CODEX_HOME='+root+'/codex-linux/home','/usr/bin/timeout',
            '--signal=TERM','--kill-after=1s',str(timeout)+'s',
            root+'/codex-linux/bin/codex','app-server','--listen','stdio://']

    def _fetch(self,method='model/list',timeout=None):
        """Small authenticated app-server handshake; no thread or turn is started."""
        if method not in ('model/list','account/rateLimits/read'):
            raise ValueError('Unsupported read-only Codex metadata method')
        timeout = self.timeout if timeout is None else min(timeout, self.timeout)
        if timeout <= 0: raise TimeoutError('Codex metadata budget exhausted')
        audit=self.root/'workspace/data/rag/codex_catalog'/uuid.uuid4().hex
        audit.mkdir(parents=True)
        command=self._command(linux_path(self.root) if self.runtime is not None else None, timeout)
        pending=queue.Queue();process=None;reader=None;started=time.monotonic()
        record={'command':command,'inference_turns_started':0,'requests':[]}
        def receive(request_id):
            while True:
                left=timeout-(time.monotonic()-started)
                if left<=0:raise TimeoutError('Codex model catalog timed out')
                try:line=pending.get(timeout=left)
                except queue.Empty:raise TimeoutError('Codex model catalog timed out') from None
                if line is None:raise RuntimeError('Codex app-server closed before model/list')
                try:event=json.loads(line)
                except ValueError:continue
                if event.get('id')==request_id:
                    if 'error' in event:raise RuntimeError('Codex model catalog request failed')
                    return event['result']
        output=(audit/'stdout.jsonl').open('xb')
        errors=(audit/'stderr.log').open('xb')
        try:
            process=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=errors)
            def read_lines():
                try:
                    for line in iter(process.stdout.readline,b''):
                        output.write(line);output.flush();pending.put(line)
                finally:pending.put(None)
            reader=threading.Thread(target=read_lines,daemon=True);reader.start()
            def send(message):
                record['requests'].append(message)
                process.stdin.write((json.dumps(message)+'\n').encode('utf-8'));process.stdin.flush()
            send({'id':0,'method':'initialize','params':{'clientInfo':{
                'name':'localmm_rag_picker','title':'LocalMM-RAG model picker','version':'0.1'}}})
            receive(0);send({'method':'initialized'})
            if method=='account/rateLimits/read':
                send({'id':1,'method':method})
                result=receive(1)
                record['response_fields']=list(result)
                return result
            models=[];cursor=None;seen=set()
            for request_id in range(1,21):
                params={'limit':100,'includeHidden':False}
                if cursor:params['cursor']=cursor
                send({'id':request_id,'method':'model/list','params':params})
                result=receive(request_id);models.extend(result['data']);cursor=result.get('nextCursor')
                if not cursor:break
                if cursor in seen:raise RuntimeError('Codex catalog repeated pagination cursor')
                seen.add(cursor)
            else:raise RuntimeError('Codex catalog pagination limit exceeded')
            record['model_count']=len(models)
            return {'data':models}
        except BaseException as error:
            record['error_type']=type(error).__name__
            raise
        finally:
            if process is not None:
                # stdin EOF normally closes the server. GNU timeout bounds WSL
                # lifetime if the Windows wrapper has to be killed afterwards.
                if process.stdin and not process.stdin.closed:process.stdin.close()
                try:process.wait(timeout=2)
                except subprocess.TimeoutExpired:process.kill();process.wait(timeout=2)
                if reader:reader.join(timeout=2)
                record['returncode']=process.returncode
            output.close();errors.close()
            record['seconds']=time.monotonic()-started
            write_json(audit/'manifest.json',record)
