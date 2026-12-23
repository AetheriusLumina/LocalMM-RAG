"""WSL child for fixed evidence jobs. The parent owns cancellation and timeout."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from threading import Thread

FLAGS=('shell_tool','unified_exec','apps','plugins','hooks','multi_agent','computer_use',
       'browser_use','browser_use_external','view_image','skill_search','code_mode_host','goals',
       'default_mode_request_user_input','memories','sleep_tool','multi_agent_v2','workspace_dependencies',
       'skill_mcp_dependency_install','image_generation','artifact','agent_message_board')

AUDIT_EVENT = re.compile(
    rb'^\d{4}-\d\d-\d\dT\S+\s+INFO\s+codex_otel\.trace_safe:\s+event\.name="([^"]+)"(?:\s|$)'
)
BASE_INSTRUCTIONS = 'Answer only the bounded source review request. No tools, files, internet, or interaction.'


def restricted_model(models, slug, effort):
    matches=[m for m in models if m.get('slug')==slug]
    if len(matches)!=1:raise ValueError('Selected model has no unique capability record')
    model = matches[0]
    if ('text' not in model.get('input_modalities', [])
            or effort not in [level.get('effort') for level in model.get('supported_reasoning_levels', [])]):
        raise ValueError('Selected model does not advertise this text and reasoning combination')
    return {**matches[0],'tool_mode':'direct','multi_agent_version':None,'use_responses_lite':False,
            'shell_type':'disabled','apply_patch_tool_type':None,'node_repl_disabled':True,
            'supports_search_tool':False,'experimental_supported_tools':[],
            'include_skills_usage_instructions':False,'include_plugin_usage_instructions':False,
            'include_apps_usage_instructions':False, 'base_instructions':BASE_INSTRUCTIONS,
            'model_messages':None}


def selected_model(home, slug, effort, bundled):
    # The authenticated CLI can offer a model newer than its executable. Use the
    # exact provider record; the caller separately validates the pick via model/list.
    cache = home / 'models_cache.json'
    if cache.is_symlink():
        raise ValueError('Unexpected link for Codex model metadata')
    if cache.is_file():
        with cache.open('rb') as stream:
            content = stream.read(32 * 1024 * 1024 + 1)
        if len(content) > 32 * 1024 * 1024:
            raise ValueError('Oversized Codex model metadata')
        return restricted_model(json.loads(content)['models'], slug, effort)
    return restricted_model(bundled(), slug, effort)


def recoverable_connection_event(event):
    """Recognize transport diagnostics emitted by the pinned CLI on its own bounded retry."""
    details = ('stream disconnected before completion: tls handshake eof',
               'workspace routing discovery failed')
    if event.get('type') == 'error' and set(event) == {'type','message'}:
        message = event.get('message')
        if isinstance(message,str) and any(
                re.fullmatch(r'Reconnecting\.\.\. [1-5]/5 \(' + re.escape(d) + r'\)', message)
                for d in details + ('stream disconnected before completion: Connection reset by peer (os error 104)', 'request timed out')):
            return 'reconnect'
    if event.get('type') == 'item.completed' and set(event) == {'type','item'}:
        item = event.get('item')
        if (isinstance(item, dict) and item.get('type') == 'error'
                and set(item) <= {'id','type','message'}
                and any(item.get('message') == 'Falling back from WebSockets to HTTPS transport. ' + d
                        for d in details)):
            return 'https_fallback'
    return None


def next_retry(event, kind, previous):
    """Track CLI status messages only. This never initiates a new connection or model call."""
    if kind=='https_fallback':
        return 0
    number=int(event['message'].split(' ',2)[1].split('/')[0])
    # The CLI may omit the first notification, but once present the
    # sequence is consecutive per channel, with a single explicit switch.
    if number not in range(1,6) or (previous and number!=previous+1):
        raise ValueError('Unexpected retry sequence in the active transport')
    return number


def record_turn(stream, sink, result):
    """Tee the CLI's normal JSONL output. Only counters and an answer digest stay in memory."""
    previous=0
    for line in stream:
        sink.write(line)
        sink.flush()
        if not line.strip():
            continue
        try:
            event = json.loads(line)
            kind = event['type']
            recovery = recoverable_connection_event(event)
            if recovery:
                result[recovery] += 1
                previous=next_retry(event,recovery,previous)
                if (result['starts'] != 1 or result['completions'] or result['answer_digest']
                        or result['https_fallback'] > 1):
                    result['failed'] = True
            elif kind == 'turn.started':
                result['starts'] += 1
            elif kind == 'turn.completed':
                result['completions'] += 1
                usage = event.get('usage', {})
                result['usage'] = {key: usage.get(key) for key in ('input_tokens', 'output_tokens')}
            elif kind == 'item.completed' and event['item']['type'] == 'agent_message':
                message = event['item']['text'].strip()
                if message:
                    result['answer_digest'] = hashlib.sha256(message.encode()).digest()
            elif (kind in ('turn.failed', 'error') or
                  (kind.startswith('item.') and event.get('item', {}).get('type') == 'error')):
                result['failed'] = True
        except (AttributeError, KeyError, TypeError, ValueError):
            result['failed'] = True
    result['end_of_stream'] = True


def run_guarded(command, env, cwd, receipt, output, model, effort, sink=None):
    """Keep the CLI in the outer supervisor's session and reject attempted tools."""
    counts = {'http_request_events': 0, 'websocket_request_events': 0, 'tool_events': 0, 'stream_events': 0}
    turn = {'starts': 0, 'completions': 0, 'reconnect': 0, 'https_fallback': 0, 'usage': {}, 'answer_digest': None,
            'failed': False, 'end_of_stream': False}
    # This standalone WSL wrapper is single-threaded. Python 3.10 has no
    # process_group keyword. setpgrp creates the same child group in our session.
    grouping = {'process_group': 0} if sys.version_info >= (3, 11) else {'preexec_fn': os.setpgrp}
    with subprocess.Popen(command, env=env, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **grouping) as child:
        output_thread = Thread(target=record_turn, args=(child.stdout, sink or sys.stdout.buffer, turn))
        output_thread.start()
        for line in child.stderr:
            event = AUDIT_EVENT.match(line)
            if event is None:
                continue
            name = event.group(1)
            if name == b'codex.api_request':
                counts['http_request_events'] += 1
            elif name in (b'codex.websocket.request', b'codex.websocket_request'):
                counts['websocket_request_events'] += 1
            elif name in (b'codex.sse_event', b'codex.websocket.event', b'codex.websocket_event'):
                counts['stream_events'] += 1
            elif name in (b'codex.tool_call_received', b'codex.tool_result', b'codex.tool_result_ready'):
                counts['tool_events'] += 1
            if counts['tool_events']:
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        code = child.wait()
        output_thread.join()
    usage = turn['usage']
    metered = all(type(usage.get(key)) is int and usage[key] > 0 for key in ('input_tokens', 'output_tokens'))
    answer_matches = (output.is_file() and
                      hashlib.sha256(output.read_text(encoding='utf-8').strip().encode()).digest() == turn['answer_digest'])
    allowed = (code == 0 and counts['stream_events'] > 0 and counts['tool_events'] == 0
               and turn['end_of_stream'] and not turn['failed'] and turn['starts'] == turn['completions'] == 1
               and metered and answer_matches)
    with receipt.open('x', encoding='utf-8') as stream:
        # The CLI does not always emit a low-level request counter on the official service.
        json.dump({'validated': allowed, 'cli_exit': code, 'logical_calls': turn['starts'],
                   'selected_model': model, 'selected_effort': effort, 'terminal_usage': usage,
                   'answer_matches': answer_matches, 'reconnect_events': turn['reconnect'],
                   'https_fallback_events': turn['https_fallback'], **counts}, stream)
    if not allowed:
        print('Scoped CLI completion or tool audit failed.', file=sys.stderr)
    return 0 if allowed else 1

def main(cli,args):
    if not args or args[0]!='exec' or args[-1]!='-' or '--image' in args or args.count('--model')!=1:
        raise ValueError('A scoped text job requires one selected text model')
    home=Path(os.environ['CODEX_HOME'])
    if not home.is_absolute() or not Path(cli).is_absolute() or not shutil.which('bwrap'):
        raise RuntimeError('Scoped evidence transport isolation unavailable')
    if subprocess.check_output([cli,'--version'],text=True,timeout=5).strip()!='codex-cli 0.160.1':
        raise RuntimeError('Scoped evidence transport not verified for this CLI version')
    with tempfile.TemporaryDirectory(prefix='localmm-text-',dir='/var/tmp') as tmp:
        root=Path(tmp)
        env={'HOME':tmp,'CODEX_HOME':str(home),'PATH':'/usr/bin:/bin','TERM':'dumb','LANG':'C.UTF-8',
             'NO_COLOR':'1','RUST_LOG':'error,codex_otel.trace_safe=info',
             'XDG_CONFIG_HOME':str(root/'xdg-config'),'XDG_DATA_HOME':str(root/'xdg-data')}
        temporary=root/'catalog-home';temporary.mkdir()
        def bundled():
            raw=subprocess.check_output([cli,'debug','models','--bundled'],env=dict(env,CODEX_HOME=str(temporary)),
                                        cwd=tmp,timeout=8,stderr=subprocess.DEVNULL)
            return json.loads(raw)['models']
        efforts = [json.loads(arg.split('=', 1)[1]) for arg in args if arg.startswith('model_reasoning_effort=')]
        if len(efforts) != 1:
            raise ValueError('One selected reasoning effort is required')
        model=selected_model(home, args[args.index('--model')+1], efforts[0], bundled)
        catalog=root/'model.json';catalog.write_text(json.dumps({'models':[model]}),encoding='utf-8')
        instructions=root/'instructions.txt';instructions.write_text(BASE_INSTRUCTIONS,encoding='utf-8')
        output=Path(args[args.index('--output-last-message')+1])
        job=output.parent.resolve(strict=True)
        sandbox=['/usr/bin/bwrap','--die-with-parent','--ro-bind','/','/','--bind',tmp,tmp,
                 '--bind',str(job),str(job),'--bind',str(home),str(home),'--chdir',tmp]
        skills=home/'skills'
        if skills.is_symlink():raise ValueError('Cannot isolate symlinked global skills')
        if skills.exists():sandbox+=['--tmpfs',str(skills)]
        for name in ('AGENTS.md','AGENTS.override.md'):
            path=home/name
            if path.is_symlink():raise ValueError('Cannot isolate symlinked global instructions')
            if path.exists():
                if not path.is_file():raise ValueError('Cannot isolate global instructions')
                sandbox+=['--ro-bind','/dev/null',str(path)]
        args=args[:-1]+['--ignore-user-config','--ignore-rules','--enable','skip_host_skill_discovery']
        for key in FLAGS:args+=['--disable',key]
        for key,value in (('model_provider','"openai"'),('suppress_unstable_features_warning','true'),('approval_policy','"never"'),('project_doc_max_bytes','0'),('web_search','"disabled"'),('mcp_servers','{}'),
                          ('model_catalog_json',json.dumps(str(catalog))),
                          ('model_instructions_file',json.dumps(str(instructions))),
                          ('include_apps_instructions','false'),('include_collaboration_mode_instructions','false'),
                          ('include_environment_context','false'),('include_permissions_instructions','false')):
            args+=['-c',key+'='+value]
        return run_guarded(sandbox+['--',cli]+args+['-'],env,tmp,job/'scoped_transport.json',output,model['slug'],efforts[0])

if __name__=='__main__':
    raise SystemExit(main(sys.argv[1],sys.argv[2:]))
