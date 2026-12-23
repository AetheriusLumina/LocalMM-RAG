"""Collect a separate source witness, then compare it to actual native AST."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import subprocess

from .native_document import native_atoms,_compact


def worker_sha():return hashlib.sha256(Path(__file__).with_name('native_markdown_audit_worker.py').read_bytes()).hexdigest()


def collect_markdown_audit(source,audit,*,container='localmm-mineru-api'):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}',container or ''):raise ValueError('Invalid source audit container')
    audit=Path(audit);audit.mkdir(parents=True,exist_ok=False)
    worker=Path(__file__).with_name('native_markdown_audit_worker.py').read_text(encoding='utf-8')
    command=['docker','exec','-i',container,'/usr/bin/timeout','--kill-after=2','25','python3','-c',worker]
    (audit/'request.json').write_text(json.dumps({'command':command,'source_sha256':hashlib.sha256(source).hexdigest(),
        'worker_sha256':worker_sha(),'container':container,'model_calls':0},indent=2),encoding='utf-8')
    try:result=subprocess.run(command,input=source,capture_output=True,timeout=35)
    except (OSError,subprocess.TimeoutExpired) as error:
        for attr,name in (('output','partial_stdout.bin'),('stderr','partial_stderr.log')):
            value=getattr(error,attr,None)
            if value is not None:(audit/name).write_bytes(value if isinstance(value,bytes) else value.encode())
        (audit/'failure.json').write_text(json.dumps({'type':type(error).__name__,'exit_confirmed':False}),encoding='utf-8')
        raise ValueError('Independent original-source audit unavailable; no partial ready') from error
    (audit/'stdout.bin').write_bytes(result.stdout);(audit/'stderr.log').write_bytes(result.stderr)
    if result.returncode:raise ValueError('Original Markdown uses unsupported/ambiguous structure; embed assets or convert to PDF')
    value=json.loads(result.stdout);value['worker_sha256']=worker_sha()
    (audit/'SOURCE_AUDIT.json').write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
    return value


def validate_markdown_audit(original,ast,audit):
    if (audit.get('schema_version')!='localmm.original-markdown-audit.v1'
            or audit.get('source_sha256')!=hashlib.sha256(original).hexdigest()
            or audit.get('parser')!='markdown-it-py' or audit.get('parser_version')!='4.2.0'
            or audit.get('worker_sha256')!=worker_sha()):
        raise ValueError('Independent Markdown witness identity differs')
    records=native_atoms(ast)
    actual_math=Counter(r['text'].replace('\r\n','\n').strip() for r in records if r['kind']=='math')
    expected_math=Counter(s.replace('\r\n','\n').strip() for s in audit['math'])
    if actual_math!=expected_math:raise ValueError('Native Markdown formula differs from original source')
    images=[r for r in records if r['kind']=='image']
    if Counter(hashlib.sha256(r['target'].encode()).hexdigest() for r in images)!=Counter(i['target_sha256'] for i in audit['images']):
        raise ValueError('Native Markdown image references differ from original source')
    text=_compact(' '.join(r['text'] for r in records))
    if any(_compact(segment) not in text for segment in audit['body_segments'] if _compact(segment)):
        raise ValueError('Native Markdown body/code content missing from original source witness')
    def segments_match(segments,text):
        text=_compact(text);offset=0
        for segment in segments:
            segment=_compact(segment)
            if not segment:continue
            position=text.find(segment,offset)
            if position<0:return False
            offset=position+len(segment)
        return True
    tables=[r['cells'] for r in records if r['kind']=='table']
    if len(tables)!=len(audit['tables']):raise ValueError('Native Markdown table structure missing/added')
    for expected,actual in zip(audit['tables'],tables):
        if len(expected)!=len(actual) or any(len(a)!=len(b) for a,b in zip(expected,actual)):
            raise ValueError('Native Markdown table dimensions differ')
        if any(not segments_match(cell['segments'],value) for row,values in zip(expected,actual) for cell,value in zip(row,values)):
            raise ValueError('Native Markdown table cells differ from original')
    notes=[r['text'] for r in records if r['kind']=='note']
    if len(notes)!=len(audit['notes']):raise ValueError('Native Markdown note count differs')
    if any(not segments_match(note['segments'],text) for note,text in zip(audit['notes'],notes)):
        raise ValueError('Native Markdown footnote content differs')
    if Counter(r['text'].rstrip('\n') for r in records if r['kind']=='code')!=Counter(audit['code_blocks']):
        raise ValueError('Native Markdown code-block structure/content differs')
