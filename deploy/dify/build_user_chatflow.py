"""Derive a local-only user Chatflow without overwriting the previous DSL."""
import argparse
import copy
from pathlib import Path
import yaml

ENCODE='''import json
import re

def main(query: str, codex_model: str = '', codex_reasoning_effort: str = '', codex_allow_online: str = 'false', book_selections_json: str = '', conversation_context_json: str = '', attachment_ids_json: str = '', request_control_json: str = '', note_actor_id: str = '', note_conversation_id: str = '', temporary_document_ids_json: str = '') -> dict:
    # Both settings belong to this message; local answers still use the local model.
    model = codex_model or ''
    effort = codex_reasoning_effort or ''
    flag = (codex_allow_online or 'false').strip().lower()
    if flag not in ('true', 'false'):
        raise ValueError("Invalid Codex availability flag")
    payload = {"query": query, "allow_codex": flag == 'true'}
    # These values are bound to sys selectors by the graph, never start inputs.
    # Older clients without system identity still receive a normal answer.
    actor_pattern = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
    if note_actor_id and note_conversation_id:
        if not re.fullmatch(actor_pattern,note_actor_id) or not re.fullmatch(actor_pattern,note_conversation_id):
            raise ValueError("Invalid authenticated note identity")
        payload["note_context"]={"owner_id":note_actor_id,"conversation_id":note_conversation_id}
    if model or effort:
        if not model or not effort:
            raise ValueError("Codex model and reasoning effort must be selected together")
        payload["codex"] = {"model": model, "reasoning_effort": effort}
    if book_selections_json:
        # Only identities cross the workflow; backend revalidates registered
        # versions and source hashes. Paths and ready flags are never accepted.
        if not isinstance(book_selections_json, str) or len(book_selections_json) > 24000:
            raise ValueError("Invalid book selection transport")
        selections = json.loads(book_selections_json)
        if not isinstance(selections, list) or any(not isinstance(item, dict)
                or set(item) != {"book_id", "version"}
                or any(not isinstance(item[key], str) for key in ("book_id", "version"))
                for item in selections):
            raise ValueError("Select registered book identities only")
        payload["book_selections"] = selections
    if conversation_context_json:
        # The standalone Dify code node cannot import our backend package.
        # Validate the same bounded transport here and again at the server.
        if not isinstance(conversation_context_json,str) or len(conversation_context_json)>24000:
            raise ValueError("Invalid conversation transport")
        context=json.loads(conversation_context_json)
        if not isinstance(context,dict) or not {"messages","omitted_messages"}<=set(context) or set(context)-{"messages","omitted_messages","focus_pair"}:
            raise ValueError("Invalid conversation fields")
        messages=context["messages"];omitted=context["omitted_messages"]
        if type(omitted) is not int or not 0<=omitted<=1000000 or not isinstance(messages,list) or len(messages)>8 or len(messages)%2:
            raise ValueError("Invalid conversation window")
        if "focus_pair" in context and (type(context["focus_pair"]) is not int or not 0<=context["focus_pair"]<len(messages)//2):
            raise ValueError("Invalid selected conversation pair")
        total=0
        for n,message in enumerate(messages):
            if not isinstance(message,dict) or set(message)!={"role","content"} or message["role"]!=("user" if n%2==0 else "assistant") or not isinstance(message["content"],str) or not message["content"].strip():
                raise ValueError("Invalid conversation message")
            total+=len(message["content"])
        if total>6000:raise ValueError("Conversation exceeds intent window")
        payload["conversation"]=context
    if attachment_ids_json:
        if not isinstance(attachment_ids_json,str) or len(attachment_ids_json)>512:raise ValueError("Invalid image attachment transport")
        ids=json.loads(attachment_ids_json)
        if not isinstance(ids,list) or len(ids)>3 or any(not isinstance(item,str) or not re.fullmatch(r"[0-9a-f]{32}",item) for item in ids) or len(set(ids))!=len(ids):
            raise ValueError("Expected unique registered image IDs only")
        if ids:payload["attachment_ids"]=ids
    if temporary_document_ids_json:
        if not isinstance(temporary_document_ids_json,str) or len(temporary_document_ids_json)>512:raise ValueError("Invalid temporary document transport")
        ids=json.loads(temporary_document_ids_json)
        if not isinstance(ids,list) or len(ids)>3 or any(not isinstance(item,str) or not re.fullmatch(r"[0-9a-f]{32}",item) for item in ids) or len(set(ids))!=len(ids):
            raise ValueError("Expected unique registered temporary document IDs only")
        if ids:payload["temporary_document_ids"]=ids
    if request_control_json:
        if not isinstance(request_control_json,str) or len(request_control_json)>256:raise ValueError("Invalid cancellation transport")
        control=json.loads(request_control_json)
        if not isinstance(control,dict) or set(control)!={"request_id","cancel_token"} or not isinstance(control["request_id"],str) or not re.fullmatch(r"[0-9a-f]{32}",control["request_id"]) or not isinstance(control["cancel_token"],str) or not re.fullmatch(r"[0-9a-f]{64}",control["cancel_token"]):
            raise ValueError("Invalid cancellation capability")
        payload["request_control"]=control
    return {"payload": json.dumps(payload, ensure_ascii=False)}
'''


DECODE=r'''import json

def main(body: str, status_code: int) -> dict:
    # Workflow success describes the DSL run, not whether the backend delivered
    # usable evidence. A terminal HTML comment carries that bounded status to
    # the chat history helper without adding visible UI text or model prose.
    status = 'error'
    answer = '本地知识库服务暂不可用，请稍后重试。'
    if status_code == 200:
        answer = '回答未通过核验，本次没有生成可靠的教材答案。'
        try:
            result = json.loads(body)
        except (ValueError, TypeError):
            result = None
        if isinstance(result, dict):
            candidate = result.get('answer')
            # Missing status supports old successful backend responses only;
            # an explicit unknown status must not become conversational facts.
            delivered = result.get('status', 'answered')
            if delivered in ('answered', 'partial', 'insufficient', 'clarify', 'error', 'cancelled') and isinstance(candidate, str) and candidate.strip():
                status, answer = delivered, candidate
    return {'answer': answer + '\n\n<!-- localmm-delivery:v1:' + status + ' -->'}
'''


def configure(document,port=8769):
    if type(port) is not int or not 1<=port<=65535:raise ValueError('Invalid local port')
    doc=copy.deepcopy(document)
    nodes={node['id']:node['data'] for node in doc['workflow']['graph']['nodes']}
    nodes['start']['variables']=[{'type':'text-input','variable':variable,'label':label,
        'required':False,'max_length':length,'default':''} for variable,label,length in [
            ('codex_model','Codex模型',100),('codex_reasoning_effort','Codex思考强度',32),
            ('codex_allow_online','Codex补救许可',5), ('book_selections_json','知识库书版本',24000),
            ('conversation_context_json','本轮对话语境',24000),('attachment_ids_json','本次图片身份',512),('request_control_json','本题取消控制',256),('temporary_document_ids_json','本场临时文档身份',512)]]
    for variable in nodes['start']['variables']:
        if variable['variable'] == 'codex_allow_online': variable['default']='false'
        if variable['variable'] == 'book_selections_json': variable['default']='[]'
    nodes['encode'].update(code=ENCODE,variables=[{'variable':'query','value_selector':['sys','query']},
        {'variable':'codex_model','value_selector':['start','codex_model']},
        {'variable':'codex_reasoning_effort','value_selector':['start','codex_reasoning_effort']},
        {'variable':'codex_allow_online','value_selector':['start','codex_allow_online']},
        {'variable':'book_selections_json','value_selector':['start','book_selections_json']},
        {'variable':'conversation_context_json','value_selector':['start','conversation_context_json']},
        {'variable':'attachment_ids_json','value_selector':['start','attachment_ids_json']},
        {'variable':'request_control_json','value_selector':['start','request_control_json']},
        {'variable':'temporary_document_ids_json','value_selector':['start','temporary_document_ids_json']},
        {'variable':'note_actor_id','value_selector':['sys','user_id']},
        {'variable':'note_conversation_id','value_selector':['sys','conversation_id']}])
    nodes['request']['url']=f'http://host.docker.internal:{port}/chat'
    # This UI run has a separate 420s budget; old 160s experiment protocols stay intact.
    nodes['request']['timeout']={'connect':10,'read':450,'write':30}
    nodes['decode']['code']=DECODE
    return doc


def portable_documents(document,compose,port):
    """Generate a matched local Chatflow and Compose overlay from one port."""
    if type(port) is not int or not 1025<=port<=65535:
        raise ValueError('Portable backend port must be 1025–65535 (Dify proxy Safe_ports)')
    if document.get('kind')!='app' or document.get('app',{}).get('mode')!='advanced-chat':
        raise ValueError('Expected the LocalMM advanced-chat workflow template')
    flow=configure(document,port)
    flow['app']['name']='LocalMM-RAG V4 本地学习助手'
    flow['app']['description']='本地教材与本场资料问答、原页来源、可选 Codex 核验。'
    overlay=copy.deepcopy(compose)
    overlay['services']['web']['environment']['LOCALMM_BACKEND_URL']=f'http://host.docker.internal:{port}'
    overlay['services']['ssrf_proxy']['environment']['LOCALMM_BACKEND_PORT']=str(port)
    return flow,overlay


def main():
    folder=Path(__file__).resolve().parent
    exported_source=folder/'localmm_rag_chatflow_v1.yml'
    source=exported_source if exported_source.is_file() else folder.parent/'dify/localmm_rag_chatflow_v1.yml'
    packaged_compose=folder/'library-v4/compose.override.yaml'
    compose_template=packaged_compose if packaged_compose.is_file() else folder/'deploy/compose.library-v4.yaml'
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,default=source)
    parser.add_argument('--output',type=Path,required=True,help='New workflow output path')
    parser.add_argument('--port',type=int,help='Backend port; 8770 for portable pair, 8769 for legacy export')
    parser.add_argument('--compose-output',type=Path,help='Also write a matching portable Compose overlay')
    parser.add_argument('--compose-template',type=Path,default=compose_template)
    args=parser.parse_args()
    original=yaml.safe_load(args.source.read_text(encoding='utf-8'))
    if args.compose_output is not None:
        try:
            doc,overlay=portable_documents(original,yaml.safe_load(args.compose_template.read_text(encoding='utf-8')),
                                          8770 if args.port is None else args.port)
        except (KeyError,TypeError,ValueError,OSError) as error:
            parser.error(f'Invalid portable configuration: {error}')
        outputs=[(args.output,doc),(args.compose_output,overlay)]
    else:
        outputs=[(args.output,configure(original,8769 if args.port is None else args.port))]
    paths=[path.resolve() for path,_ in outputs]
    if len(set(paths))!=len(paths) or any(path.exists() for path in paths):
        parser.error('Choose new, distinct output files')
    for path,document in outputs:
        path.parent.mkdir(parents=True,exist_ok=True)
        with path.open('x',encoding='utf-8') as output:
            yaml.safe_dump(document,output,allow_unicode=True,sort_keys=False)
        print(path)


if __name__=='__main__':main()
