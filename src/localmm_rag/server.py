"""Loopback HTTP adapter for chat and optional durable PDF ingestion."""
import argparse
import json
import mimetypes
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
import threading
from urllib.parse import urlsplit,parse_qs
import re
import uuid
import sqlite3
from .engine import RagEngine
from .source_support import local_only
from .evidence import checked_asset_bytes
from .codex_catalog import CodexCatalog,choice_shape
from .library_selection import parse_book_selections
from .service_limits import collect_service_limits
from .library_store import MAX_UPLOAD_BYTES
from .conversation import validate_conversation
from .attachments import AttachmentStore,MAX_IMAGE_BYTES,validate_attachment_ids
from .cancellation import (CancelRegistry,RequestCancelled,cancellation_scope,checkpoint,
    parse_cancel_control,completed_audits,release_completed_audits)
from .indexing import write_json
from .runtime_process import RuntimeExitUnconfirmed
from .learning_notes import NotesStore,note_context
from .note_search import NoteSearch,cached_question,personal_navigation,related_markdown
from .note_reviews import NoteReviews,ReviewConflict
from .temporary_documents import validate_document_ids
from .temporary_http import DocumentBytes

MAX_CHAT_BYTES=64*1024
RUNTIME_CONTROL={'cancellation_mode':'owned_io_and_session','runtime_interrupt_supported':True,
                 'provider_exit_policy':'serial_fence_or_quarantine'}


def parse_question(body):
    return parse_request(body)[0]


def parse_request(body,content_type='application/json',origin=None):
    # Keep the original three-value public interface for existing callers.
    return parse_chat_request(body, content_type, origin)[:3]


def parse_chat_request(body,content_type='application/json',origin=None):
    # Preserve this four-value adapter for existing integrations.
    return parse_chat_payload(body,content_type,origin)[:4]


def parse_chat_payload(body,content_type='application/json',origin=None):
    # Preserve the five-value context interface as new attachment IDs are added.
    return parse_chat_envelope(body,content_type,origin)[:5]


def parse_chat_envelope(body,content_type='application/json',origin=None):
    # This endpoint is server-to-server (Dify HTTP node). Reject browser simple
    # POSTs before any local inference or online fallback can spend resources.
    if content_type.split(';',1)[0].strip().lower()!='application/json' or origin is not None:
        raise ValueError('Expected a server-to-server JSON request without Origin')
    if len(body)>MAX_CHAT_BYTES:
        raise ValueError('Request too large')
    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result: raise ValueError('Duplicate request field')
            result[key] = value
        return result
    def invalid_constant(value): raise ValueError('Nonfinite JSON value')
    data=json.loads(body, object_pairs_hook=unique_pairs, parse_constant=invalid_constant)
    if not isinstance(data,dict) or not isinstance(data.get('query'),str) or not data['query'].strip() or len(data['query'])>1000:
        raise ValueError('Expected a nonempty question of at most 1000 characters')
    choice=data.get('codex')
    if choice is not None:choice=choice_shape(choice)
    allow_codex=data.get('allow_codex',True)
    if type(allow_codex) is not bool:raise ValueError('Expected boolean allow_codex')
    selections = parse_book_selections(data.get('book_selections'))
    validate_document_ids(data.get('temporary_document_ids'))
    return data['query'],choice,allow_codex,selections,validate_conversation(data.get('conversation')),validate_attachment_ids(data.get('attachment_ids'))


def make_handler(engine, busy, catalog, *, library_api=None, book_runtime=None,
                 mineru_url='http://127.0.0.1:8000',attachment_store=None,serial_ollama=False,notes_store=None,notes_recall_policy=None,notes_review_enabled=False,temporary_api=None,codex_enabled=True,access=None):
    """Inject adapters so protocol tests need neither sockets nor inference."""
    cancellations=CancelRegistry(serial_ollama=serial_ollama)
    quarantined=threading.Event()
    from .study_task import StudyTrail
    import os
    study_trail=StudyTrail() if os.environ.get('LOCALMM_STUDY_BOOKMARKS')=='1' else None
    note_search=NoteSearch(notes_store) if notes_store is not None and notes_recall_policy is not None else None
    if notes_recall_policy is not None and (not isinstance(notes_recall_policy,dict) or
        set(notes_recall_policy)!={'threshold','limit','budget_seconds'}):raise ValueError('Invalid note recall policy')
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(15)
        def json_response(self,code,payload):
            content=json.dumps(payload,ensure_ascii=False).encode('utf-8')
            self.send_response(code);self.send_header('Content-Type','application/json; charset=utf-8')
            self.send_header('Content-Length',str(len(content)));self.send_header('Cache-Control','no-store')
            self.end_headers();self.wfile.write(content)

        def binary_response(self, content, media, *, filename=None):
            self.send_response(200);self.send_header('Content-Type', media)
            if filename: self.send_header('Content-Disposition', 'inline; filename="' + filename + '"')
            self.send_header('Content-Length', str(len(content)));self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers();self.wfile.write(content)

        def read_body(self, maximum):
            # Reject before reading: neither chunked uploads nor unread oversized
            # bodies may be reinterpreted as another request on this connection.
            self.close_connection = True
            if self.headers.get('Origin') is not None: raise PermissionError('Unexpected browser origin')
            if self.headers.get('Transfer-Encoding') is not None: raise ValueError('Chunked bodies are not accepted')
            lengths = self.headers.get_all('Content-Length') if hasattr(self.headers, 'get_all') else [self.headers.get('Content-Length')]
            if not lengths or len(lengths) != 1: raise ValueError('Expected one Content-Length')
            value = lengths[0]
            if not isinstance(value, str) or not value.isascii() or not value.isdigit(): raise ValueError('Invalid request length')
            size = int(value)
            if size > maximum: raise OverflowError('Request too large')
            if size < 1: raise ValueError('Empty body')
            body = self.rfile.read(size)
            if len(body) != size: raise ValueError('Incomplete request')
            return body

        def require_web(self):
            if access is None or access.allows(self.headers):
                return True
            self.close_connection=True
            self.json_response(403,{'error':'Use the paired chat page'})
            return False

        def do_GET(self):
            if self.path!='/health' and not self.require_web():return
            if self.path.startswith(('/temporary-documents','/temporary-contexts/')):
                if temporary_api is None:return self.json_response(404,{'error':'Temporary documents not configured'})
                code,payload=temporary_api.dispatch('GET',self.path,self.headers.get('X-LocalMM-Owner'))
                if isinstance(payload,DocumentBytes):return self.binary_response(payload.content,payload.media_type,filename=payload.filename)
                return self.json_response(code,payload)
            if urlsplit(self.path).path.startswith('/learning-notes/'):
                if notes_store is None:return self.json_response(404,{'error':'Learning notes not configured'})
                try:
                    parts=urlsplit(self.path);match=re.fullmatch(r'/learning-notes/([0-9a-f]{32})(/sources)?',parts.path)
                    query=parse_qs(parts.query,keep_blank_values=True)
                    if not match or set(query)!={'owner'} or len(query['owner'])!=1:raise ValueError('Invalid note route')
                    identifier,originals=match.groups();owner=query['owner'][0]
                    note=NoteReviews(notes_store).view(identifier,owner) if notes_review_enabled else notes_store.get(identifier,owner)
                    if originals:
                        if book_runtime is None:raise ValueError('Registered book runtime not available')
                        selected=list({(s['book_id'],s['version']) for s in note['sources']})
                        resolved=book_runtime.resolve([{'book_id':b,'version':v} for b,v in selected])
                        return self.json_response(200,{'note_id':identifier,'owner_id':owner,
                          'sources':notes_store.originals(identifier,owner,resolved.index)})
                    return self.json_response(200,note)
                except KeyError:return self.json_response(404,{'error':'Learning note not available'})
                except (ValueError,OSError):return self.json_response(400,{'error':'Invalid or changed note source'})
            if self.path.startswith('/chat-attachments/'):
                if attachment_store is None:return self.json_response(404,{'error':'Attachments not configured'})
                try:
                    if not re.fullmatch(r'/chat-attachments/[0-9a-f]{32}',self.path):raise ValueError('Invalid image identity')
                    asset=attachment_store.resolve([self.path.rsplit('/',1)[1]])[0]
                    content=checked_asset_bytes(asset['path'],asset['sha256'])
                except (ValueError,OSError):return self.json_response(409,{'error':'Registered image unavailable or changed'})
                return self.binary_response(content,asset['media_type'])
            if self.path == '/service-limits':
                return self.json_response(200, collect_service_limits(catalog, mineru_url))
            if self.path.startswith('/library/sources/'):
                if book_runtime is None: return self.json_response(404, {'error': 'Library is not configured'})
                try:
                    parts = self.path.split('/')
                    if len(parts) != 6 or parts[-1] not in ('source.pdf','source.original'): raise ValueError('Invalid source route')
                    selected = parse_book_selections([{'book_id': parts[3], 'version': parts[4]}])[0]
                    kind='pdf'
                    if parts[-1]=='source.original':source,sha,kind=book_runtime.source_original(**selected)
                    else:source,sha=book_runtime.source_pdf(**selected)
                    content = checked_asset_bytes(source, sha)
                except KeyError: return self.json_response(404, {'error': 'Book version is not available'})
                except ValueError: return self.json_response(400, {'error': 'Invalid or changed book source'})
                except OSError: return self.json_response(409, {'error': 'Book source no longer matches its registered version'})
                media={'csv':'text/csv; charset=utf-8','md':'text/markdown; charset=utf-8',
                    'docx':'application/vnd.openxmlformats-officedocument.wordprocessingml.document','pdf':'application/pdf'}
                return self.binary_response(content,media[kind],filename='source.'+kind)
            if self.path == '/library' or self.path.startswith('/library/'):
                if library_api is None: return self.json_response(404, {'error': 'Library is not configured'})
                code, payload = library_api.dispatch('GET', self.path, origin=self.headers.get('Origin'))
                return self.json_response(code, payload)
            if self.path=='/codex/models':
                if not codex_enabled:return self.json_response(503,{'error':'当前独立后端未配置 Codex，仍可使用本地文字问答。'})
                try:return self.json_response(200,catalog.get())
                except (ValueError,RuntimeError,OSError,TimeoutError):
                    return self.json_response(503,{'error':'Codex模型目录暂不可用，请重试；本地回答配置未改变。'})
            if self.path=='/health':
                return self.json_response(200,{'status':'runtime_exit_unconfirmed' if quarantined.is_set() else 'ready','model':engine.generator.model,
                    'model_digest':engine.generator.identity['digest'],'corpus_sha256':engine.index.source_sha,'is_busy':busy.locked()})
            if self.path=='/sources/textbook.pdf':
                # A single known source, never a user-controlled filesystem path.
                if getattr(engine,'pdf',None) is None:
                    return self.json_response(404,{'error':'No default source; select a ready book version'})
                try:content=checked_asset_bytes(engine.pdf,engine.pdf_sha)
                except (OSError,ValueError):return self.json_response(409,{'error':'Source no longer matches the indexed document'})
                return self.binary_response(content, 'application/pdf', filename='textbook.pdf')
            if self.path.startswith('/assets/'):
                sha=self.path.removeprefix('/assets/')
                try:
                    path = book_runtime.asset(sha) if book_runtime is not None else engine.assets.get(sha)
                    if path is None:return self.json_response(404,{'error':'Asset not allowlisted'})
                    content=checked_asset_bytes(path,sha)
                except (OSError,ValueError):return self.json_response(409,{'error':'Asset no longer matches registered source'})
                return self.binary_response(content, mimetypes.guess_type(path.name)[0] or 'application/octet-stream')
            self.json_response(404,{'error':'Unknown endpoint'})

        def do_POST(self):
            if self.path!='/chat' and not self.require_web():return
            if self.path=='/chat/admit' and access is not None:
                try:
                    access.admit(parse_cancel_control(json.loads(self.read_body(256))))
                except (ValueError,PermissionError,OverflowError,OSError):
                    return self.json_response(400,{'error':'Invalid admission'})
                return self.json_response(200,{'accepted':True})
            if urlsplit(self.path).path=='/temporary-documents':
                if temporary_api is None:return self.json_response(404,{'error':'Temporary documents not configured'})
                try:body=self.read_body(temporary_api.service.max_upload_bytes)
                except PermissionError:return self.json_response(403,{'error':'Use the authenticated chat page'})
                except OverflowError:return self.json_response(413,{'error':'Temporary document too large'})
                except (ValueError,OSError,TimeoutError):return self.json_response(400,{'error':'Invalid complete document'})
                code,payload=temporary_api.dispatch('POST',self.path,self.headers.get('X-LocalMM-Owner'),body,self.headers.get('Content-Type',''))
                return self.json_response(code,payload)
            if urlsplit(self.path).path.startswith('/learning-notes/'):
                if notes_store is None or not notes_review_enabled:return self.json_response(404,{'error':'Note review not configured'})
                try:
                    if not re.fullmatch(r'/learning-notes/[0-9a-f]{32}/reviews',self.path):raise ValueError('Invalid review route')
                    if self.headers.get('Content-Type','').split(';',1)[0].strip().lower()!='application/json':raise ValueError('Expected JSON review')
                    body=self.read_body(8192)
                    def unique(pairs):
                        result={}
                        for key,value in pairs:
                            if key in result:raise ValueError('Duplicate review field')
                            result[key]=value
                        return result
                    data=json.loads(body,object_pairs_hook=unique)
                    if not isinstance(data,dict) or set(data)!={'owner_id','action','comment','expected_revision','request_id'}:raise ValueError('Invalid review fields')
                    owner=data.pop('owner_id')
                    return self.json_response(200,NoteReviews(notes_store).change(self.path.split('/')[2],owner,**data))
                except ReviewConflict:return self.json_response(409,{'error':'Review changed; reload before writing'})
                except KeyError:return self.json_response(404,{'error':'Learning note not available'})
                except PermissionError:return self.json_response(403,{'error':'Use the authenticated note page'})
                except OverflowError:return self.json_response(413,{'error':'Review body too large'})
                except (ValueError,TypeError,UnicodeError):return self.json_response(400,{'error':'Invalid review request'})
                except (OSError,sqlite3.Error):return self.json_response(503,{'error':'Note review temporarily unavailable'})
            if self.path=='/chat/progress':
                try:
                    body=self.read_body(256)
                    if self.headers.get('Content-Type','').split(';',1)[0].strip().lower()!='application/json':raise ValueError('Expected JSON progress capability')
                    def unique_progress(pairs):
                        value={}
                        for key,item in pairs:
                            if key in value:raise ValueError('Duplicate progress field')
                            value[key]=item
                        return value
                    return self.json_response(200,cancellations.read_progress(json.loads(body,object_pairs_hook=unique_progress)))
                except PermissionError:return self.json_response(403,{'error':'Invalid request capability or origin'})
                except (ValueError,UnicodeError,RecursionError,OverflowError,OSError,TimeoutError):
                    return self.json_response(400,{'error':'Expected a valid progress capability'})
            if self.path=='/chat/cancel':
                try:
                    body=self.read_body(512)
                    if self.headers.get('Content-Type','').split(';',1)[0].strip().lower()!='application/json':
                        raise ValueError('Expected JSON cancellation')
                    # Strict duplicate rejection matches the chat envelope.
                    def unique(pairs):
                        result={}
                        for key,value in pairs:
                            if key in result:raise ValueError('Duplicate cancellation field')
                            result[key]=value
                        return result
                    control=parse_cancel_control(json.loads(body,object_pairs_hook=unique))
                    status=cancellations.cancel(control)
                    return self.json_response(200,{'status':status,**RUNTIME_CONTROL})
                except PermissionError:return self.json_response(403,{'error':'Invalid cancellation capability or origin'})
                except OverflowError:return self.json_response(429,{'error':'Cancellation control capacity exceeded'})
                except (ValueError,UnicodeError,RecursionError,OSError,TimeoutError):
                    return self.json_response(400,{'error':'Expected a valid cancellation capability'})
            if urlsplit(self.path).path=='/chat-attachments':
                if attachment_store is None:return self.json_response(404,{'error':'Attachments not configured'})
                try:
                    query=parse_qs(urlsplit(self.path).query,keep_blank_values=True)
                    if set(query)!={'filename'} or len(query['filename'])!=1:raise ValueError('Invalid image name')
                    body=self.read_body(MAX_IMAGE_BYTES)
                    asset=attachment_store.upload(body,query['filename'][0],self.headers.get('Content-Type','').split(';',1)[0])
                    if getattr(getattr(engine,'generator',None),'local_vision',False) is True:
                        asset={**asset,'local_vision':True}
                    return self.json_response(201,{'attachment':asset})
                except PermissionError:return self.json_response(403,{'error':'Use the authenticated chat page'})
                except OverflowError:return self.json_response(413,{'error':'Image exceeds project byte limit'})
                except (ValueError,OSError,TimeoutError):return self.json_response(400,{'error':'Expected a complete static PNG, JPEG or WebP image'})
            if self.path=='/library/remove':
                if access is None or library_api is None or book_runtime is None:
                    return self.json_response(403,{'error':'Paired library required'})
                if not busy.acquire(blocking=False):
                    return self.json_response(409,{'error':'Another operation is still running'})
                try:
                    from .library_removal import remove_version
                    result=remove_version(library_api.store,json.loads(self.read_body(1024)))
                    book_runtime._engines.clear()
                    book_runtime._query_caches.clear()
                    return self.json_response(200,result)
                except KeyError:return self.json_response(404,{'error':'Unknown version'})
                except (PermissionError,ValueError,OverflowError,OSError,sqlite3.Error):
                    return self.json_response(409,{'error':'Could not confirm version removal'})
                finally:busy.release()
            if self.path == '/library' or self.path.startswith('/library/'):
                if library_api is None:return self.json_response(404, {'error': 'Library is not configured'})
                maximum = library_api.store.max_upload_bytes if urlsplit(self.path).path == '/library/uploads' else 32768
                try: body = self.read_body(maximum)
                except PermissionError:return self.json_response(403, {'error': 'Use the authenticated chat page'})
                except OverflowError:return self.json_response(413, {'error': 'Request too large'})
                except (ValueError, OSError, TimeoutError):return self.json_response(400, {'error': 'Invalid complete request'})
                code, payload = library_api.dispatch('POST', self.path, body,
                    self.headers.get('Content-Type', ''), self.headers.get('Origin'))
                return self.json_response(code, payload)
            if self.path!='/chat':return self.json_response(404,{'error':'Unknown endpoint'})
            try:
                body = self.read_body(MAX_CHAT_BYTES)
                query,choice,allow_codex,selections,conversation,attachment_ids=parse_chat_envelope(body,self.headers.get('Content-Type',''),self.headers.get('Origin'))
                control=parse_cancel_control(json.loads(body).get('request_control'))
                personal_context=note_context(json.loads(body).get('note_context'))
                document_ids=validate_document_ids(json.loads(body).get('temporary_document_ids'))
                if access is not None and not access.consume(personal_context,control):
                    return self.json_response(403,{'error':'This turn needs a fresh grant from the paired chat page'})
            except (ValueError,UnicodeError,TimeoutError,OSError,OverflowError,RecursionError):
                return self.json_response(400,{'error':'请提供有效的完整问题（最多1000字）。'})
            try:
                if attachment_ids and attachment_store is None:raise ValueError('Attachments not configured')
                attachments=attachment_store.resolve(attachment_ids) if attachment_ids else []
            except (ValueError,OSError):return self.json_response(409,{'error':'本次图片附件不可用或已变化，请重新添加。'})
            from .learning import note_requested as wants_note
            # A request to keep a study card can be satisfied from the active
            # books. It must not ship personal context to a review provider.
            bookmark_only=bool(study_trail is not None and notes_store is not None and personal_context
                and conversation and conversation.get('messages') and not attachments and not document_ids
                and wants_note(query))
            from .note_search import separate_sources_request
            open_references=separate_sources_request(query)
            if bookmark_only or open_references:
                allow_codex,choice=False,None
            if getattr(engine,'source_review_enabled',False) and local_only(query):
                allow_codex,choice=False,None
            # Online permission for textbook questions must not switch off private
            # navigation or make access to a saved record depend on the online catalog.
            if (allow_codex and study_trail is not None and note_search is not None
                    and personal_context and not conversation and not attachments
                    and not document_ids and personal_navigation(query)):
                allow_codex,choice=False,None
            if ((attachments or document_ids) and getattr(engine,'source_review_enabled',False)
                    and getattr(getattr(engine,'generator',None),'local_vision',False) is True):
                allow_codex,choice=False,None
            if not codex_enabled:
                # A fresh CLI instance has no operator-selected Codex runtime.
                # Never resolve the private model catalog or use that identity.
                allow_codex,choice=False,None
                if attachments and getattr(getattr(engine,'generator',None),'local_vision',False) is not True:
                    return self.json_response(503,{'error':'当前独立后端未配置 Codex，暂无法读取图片附件。'})
            try:
                if allow_codex:
                    choice=catalog.resolve(choice)
                    if attachments:
                        # Do not rely on the browser's image-capability control:
                        # validate the actual selected/default model before inference.
                        current=catalog.get()
                        if choice is None:choice=catalog.resolve(current['defaults'])
                        selected=next((row for row in current['data'] if row['model']==choice['model']),None)
                        if selected is None or 'image' not in selected.get('inputModalities',[]):
                            raise ValueError('本次图片需要支持图片输入的Codex模型，请重新选择。')
            except ValueError as error:return self.json_response(400,{'error':str(error)})
            except (RuntimeError,OSError,TimeoutError):
                return self.json_response(503,{'error':'无法核验Codex模型配置，请刷新目录后重试。'})
            if not busy.acquire(blocking=False):
                return self.json_response(503,{'error':'本地模型正在回答或处理入库任务，请稍后重试。'})
            token=None
            endpoint_outcome={'status':'started'}
            try:
                if control is not None:
                    try:
                        token=cancellations.start(control)
                        token.drain_on_cancel=access is not None
                    except PermissionError:return self.json_response(403,{'error':'Invalid cancellation capability'})
                    except ValueError:return self.json_response(409,{'error':'Request control ID already used'})
                    except OverflowError:return self.json_response(429,{'error':'Cancellation control capacity exceeded'})
                with cancellation_scope(token):
                    checkpoint()
                    from .cancellation import report_progress
                    report_progress('preparing')
                    try:
                        if selections and book_runtime is None: raise ValueError('Library not configured')
                        selected_engine = book_runtime.resolve(selections) if book_runtime is not None else engine
                        if document_ids:
                            if temporary_api is None or personal_context is None:raise ValueError('Authenticated temporary document context required')
                            versions=[{'book_id':p['book_id'],'version':p['version']} for p in selected_engine.book_profiles.values()]
                            context_id,_=temporary_api.service.create_context(personal_context['owner_id'],personal_context['conversation_id'],document_ids,versions)
                            selected_engine=temporary_api.service.resolve_context(personal_context['owner_id'],context_id)
                    except (ValueError, KeyError, OSError):
                        return self.json_response(409, {'error': '本场文档尚未就绪、会话不匹配或来源已变化，请刷新文档状态。' if document_ids else '所选书版本尚未就绪或来源已变化，请刷新资料列表。'})
                    options={'codex_choice':choice,'allow_codex':allow_codex}
                    if conversation is not None:options['conversation']=conversation
                    if attachments:options['attachments']=attachments
                    if (study_trail is not None and note_search is not None and personal_context and
                            not attachments and not conversation and not document_ids and not allow_codex
                            and isinstance(selected_engine,RagEngine)):
                        options['note_navigation']=True
                    if (open_references and study_trail is not None and personal_context and conversation
                            and study_trail.reference(personal_context) and not allow_codex and not attachments
                            and not document_ids and isinstance(selected_engine,RagEngine)):
                        options['note_navigation']=True
                    if bookmark_only and isinstance(selected_engine,RagEngine):
                        options['bookmark_only']=True
                    result=selected_engine.chat(query,**options)
                    result = dict(result)
                    study_body = result.pop('_study_body', None)
                    scoped_review=result.pop('_scoped_text_review',False)
                    preview_title=result.pop('_excerpt_title',None)
                    pending_review = result.pop('_pending_evidence_review', False)
                    learning_mode = result.pop('_learning_only', None)
                    # Keep the optional second retrieval inside the cancellable request.
                    # It can select a link, never an answer or a new item of book evidence.
                    picked=None
                    witnesses=[]
                    by_lesson=False
                    if (study_trail is not None and note_search is not None and personal_context
                            and learning_mode=='recall' and not allow_codex and not attachments and not document_ids
                            and not (conversation and (conversation['messages'] or conversation['omitted_messages']))):
                        from .learning import lookup_note
                        from .note_search import topic_pick,personal_recap_request
                        if lookup_note(query) or personal_recap_request(query):
                            try:
                                import time
                                owner=personal_context['owner_id']
                                ix=selected_engine.index
                                ref=result.get('trace_id')
                                cached=cached_question(ix,query)
                                if cached:
                                    first=note_search.related(owner,*cached,ix,exclude_trace_id=ref,**notes_recall_policy)
                                    if first['status']=='complete' and not first['items']:
                                        cards=note_search.recent_excerpts(owner,ix,exclude_trace_id=ref,limit=8,
                                            budget_seconds=notes_recall_policy['budget_seconds'],details=True)
                                        from .note_search import lesson_match
                                        picked=lesson_match(query,cards,note_search,owner,ix,personal=True)
                                        if picked:
                                            by_lesson=True
                                            endpoint_outcome['topic_check']={'count':len(cards),'chosen':True,
                                                                              'method':'lesson_and_quote'}
                                        elif len(cards)>=2 and lookup_note(query):
                                            start_pick=time.monotonic()
                                            report_progress('local_answer')
                                            picked=topic_pick(query,cards,selected_engine,start_pick+12,witnesses=witnesses)
                                            endpoint_outcome['topic_check']={'count':len(cards),'chosen':bool(picked),
                                                'seconds':time.monotonic()-start_pick}
                            except Exception as err:
                                endpoint_outcome['topic_check']={'error':type(err).__name__}
                                picked=None
                    report_progress('delivering')
                    endpoint_outcome['engine_trace_id']=result.get('trace_id')
                    checkpoint()
                    cancellations.complete(token)
                    endpoint_outcome['status']='completed'
                    captured_note=None
                    verified=False
                    history_bearing=bool(conversation and (conversation['messages'] or conversation['omitted_messages']))
                    if study_trail is not None and notes_store is not None and personal_context is not None:
                        from .learning import note_requested
                        from .study_task import source_card
                        try:
                            from .study_task import excerpt_eligible
                            clean=excerpt_eligible(result,document_ids,attachments,scoped_review)
                            verified=study_trail.verify(personal_context,getattr(selected_engine,'book_profiles',{}),
                                                        conversation,query,clean)
                            if verified and note_requested(query) and (not learning_mode or learning_mode=='bookmark'):
                                from .study_task import study_steps
                                from .learning_notes import _sha,topic_fingerprints
                                if preview_title and learning_mode=='bookmark' and isinstance(selected_engine,RagEngine):
                                    card=(preview_title,{k:result[k] for k in ('answer','status','trace_id','sources')})
                                else:
                                    card=source_card(conversation,selected_engine.index,result)
                                if card:
                                    title,excerpt=card
                                    owner=personal_context['owner_id']
                                    opening=next(m['content'] for m in conversation['messages'] if m['role']=='user')
                                    steps=study_steps(query,conversation,selected_engine.index)
                                    prompts=[m['content'] for m in conversation['messages'] if m['role']=='user']
                                    topics=topic_fingerprints(prompts,excerpt['trace_id'])
                                    captured_note=notes_store.capture(owner,personal_context['conversation_id'],
                                        title,excerpt,selected_engine.index,origin_digest=_sha(opening.strip()),steps=steps,topic_keys=topics)
                                    if captured_note:
                                        identifier=captured_note['note_id']
                                        receipt={'status':'saved_unverified','kind':'source_excerpt',**captured_note}
                                        endpoint_outcome['learning_note']=receipt
                                        result['learning_note']=receipt
                                        if steps:
                                            from .learning_notes import attempted_steps
                                            result['answer']+='\n\n'+attempted_steps(dict(study_steps=steps,answer=excerpt['answer']))
                                        result['answer']+='\n\n已保存[教材摘录草稿](/localmm/api/learning-notes/'+identifier+')。'
                                        result['answer']+=('另存了你的尝试标签，供本人复习。' if steps else
                                                           '只保存教材原句和出处，未记录个人作答或模型结论。')
                                        if notes_review_enabled:
                                            result['answer']+=' [查看 / 纠错](/localmm/notes/'+identifier+')'
                                        if note_search is not None:
                                            import time
                                            members=[m for _,m in selected_engine.index.members]
                                            if members and urlsplit(members[0].api).hostname in ('127.0.0.1','localhost','::1'):
                                                members[0].embed(title,deadline=time.monotonic()+4)
                                                cached=cached_question(selected_engine.index,title)
                                                if cached:
                                                    note_search.index_note(identifier,owner,*cached)
                                                    endpoint_outcome['excerpt_indexed']=True
                        except Exception as error:
                            endpoint_outcome['excerpt_error']=type(error).__name__
                    if captured_note is not None:
                        if not endpoint_outcome.get('excerpt_indexed'):
                            result['answer']+=' 本轮未确认搜索索引，建议从链接打开。'
                    elif notes_store is not None and personal_context is not None and (history_bearing or document_ids):
                        # Prior explanations may derive from temporary images.
                        # Book citations do not grant permission to persist that
                        # history across chats. Fail closed until provenance is
                        # transported by a trusted retention-aware conversation store.
                        endpoint_outcome['learning_note']={'status':'not_eligible_temporary_document' if document_ids else 'not_eligible_untrusted_history'}
                        from .learning import note_requested
                        if note_requested(query):
                            if endpoint_outcome.get('excerpt_error'):
                                endpoint_outcome['learning_note']={'status':'excerpt_error'}
                                reason='整理教材摘录或核对来源时出错，未能确认保存。请先检查笔记列表，核对原文后再试。'
                            else:
                                reason=('这次使用了本场临时资料。' if document_ids else
                                        '本次追问含有历史消息，无法确认哪些内容可以跨会话保留。')
                                reason='本轮未保存到笔记库。'+reason+'如需保存，请在新会话里仅选教材，重新提出完整问题。'
                            result['learning_note']=dict(endpoint_outcome['learning_note'])
                            result['answer']=reason+'\n\n'+result['answer']
                    elif learning_mode:
                        endpoint_outcome['learning_note']={'status':'not_eligible_learning_request'}
                    elif notes_store is not None and personal_context is not None and pending_review:
                        result['learning_note'] = {'status': 'pending_evidence_review'}
                        endpoint_outcome['learning_note'] = result['learning_note']
                        result['answer'] += '\n\n这份回答仍待证据复核，本轮未自动保存为复习笔记。'
                    elif notes_store is not None and personal_context is not None:
                        try:
                            note=notes_store.capture(personal_context['owner_id'],personal_context['conversation_id'],
                                query,result,selected_engine.index,has_temporary_images=bool(attachments),study_body=study_body)
                            captured_note=note
                            if note:
                                result={**result,'learning_note':{'status':'saved_unverified',**note},
                                  'answer':result['answer']+'\n\n[学习笔记草稿（Markdown）](/localmm/api/learning-notes/'+note['note_id']+')'+
                                      (' · [查看 / 纠错](/localmm/notes/'+note['note_id']+')' if notes_review_enabled else '')}
                            endpoint_outcome['learning_note']={'status':'saved_unverified',**note} if note else {'status':'not_eligible'}
                        except Exception as error:
                            # Optional capture cannot discard a completed answer.
                            # The error is part of the private endpoint audit even
                            # when a client has no cancellation capability.
                            failure={'status':'unavailable','error_type':type(error).__name__}
                            result={**result,'learning_note':failure};endpoint_outcome['learning_note']=failure
                            if getattr(engine,'work_root',None) is not None:
                                try:
                                    folder=Path(engine.work_root)/'workspace/data/rag/note_capture_failures';folder.mkdir(parents=True,exist_ok=True)
                                    write_json(folder/(uuid.uuid4().hex+'.json'),{'trace_id':result.get('trace_id'),**failure})
                                except OSError:
                                    failure['audit_persisted']=False
                                    self.log_error('Learning-note error audit unavailable')
                    if (note_search is not None and learning_mode!='quiz' and personal_context is not None and not history_bearing and not document_ids
                        and not attachments and result.get('status') in ('answered','partial','insufficient')):
                        navigation={'status':'cache_missing','items':[]}
                        try:
                            cached=cached_question(selected_engine.index,query)
                            if cached is not None:
                                profile,vector=cached
                                if captured_note is not None:
                                    note_search.index_note(captured_note['note_id'],personal_context['owner_id'],profile,vector)
                                navigation=note_search.related(personal_context['owner_id'],profile,vector,
                                    selected_engine.index,exclude_trace_id=result.get('trace_id'),**notes_recall_policy)
                                if picked and navigation['status']=='complete' and not navigation['items']:
                                    # Revalidate account, source, correction and withdrawal after inference.
                                    current=note_search.recent_excerpts(personal_context['owner_id'],selected_engine.index,
                                        exclude_trace_id=result.get('trace_id'),limit=8,
                                        budget_seconds=notes_recall_policy['budget_seconds'],details=True)
                                    from .note_search import recent_versions
                                    if by_lesson and lesson_match(query,current,note_search,personal_context['owner_id'],
                                                                   selected_engine.index,personal=True)!=picked:
                                        picked=None
                                    related=recent_versions(current,picked,notes_recall_policy['limit'])
                                    if related and set(witnesses)<={r['note_id'] for r in related}:
                                        navigation['items']=related
                                        navigation['retrieval_method']=('lesson_and_quote' if by_lesson else 'related_topic_agreement' if witnesses
                                                                        else 'local_topic_agreement')
                                elif (study_trail is not None and not allow_codex and learning_mode=='recall'
                                      and navigation['status']=='complete' and navigation['items']):
                                    from .note_search import recent_vector_links,lesson_links
                                    current=note_search.recent_excerpts(personal_context['owner_id'],selected_engine.index,
                                        exclude_trace_id=result.get('trace_id'),limit=8,
                                        budget_seconds=notes_recall_policy['budget_seconds'],details=True,
                                        anchor_ids=tuple(item['note_id'] for item in navigation['items']))
                                    combined=recent_vector_links(query,navigation['items'],current,notes_recall_policy['limit'])
                                    combined=lesson_links(query,combined,current,note_search,personal_context['owner_id'],
                                                          selected_engine.index,notes_recall_policy['limit'])
                                    if combined!=navigation['items']:
                                        navigation['items']=combined
                                        navigation['retrieval_method']='vector_with_linked_excerpt'
                                if navigation['items']:
                                    if (study_trail is not None and not allow_codex and learning_mode=='recall'
                                            and not attachments and not document_ids and not history_bearing
                                            and navigation['items'][0]['question'].startswith('复习　')):
                                        from .note_search import active_record,recap_preview
                                        preview=recap_preview(query,note_search,personal_context['owner_id'],
                                            selected_engine.index,navigation['items'][0],
                                            exclude=result.get('trace_id'),budget=notes_recall_policy['budget_seconds'])
                                        if preview:
                                            result['answer']=preview
                                            navigation['current_excerpt_displayed']=True
                                            study_trail.remember_reference(personal_context,navigation['items'][0]['note_id'])
                                        from .learning_notes import attempted_steps
                                        found=active_record(note_search,personal_context['owner_id'],
                                                            selected_engine.index,navigation['items'][0])
                                        if (preview and found and found.get('origin_digest') and found.get('study_steps')
                                                and re.search('易错|弄混|怎么想|思路|想错|哪步|哪一步|错在|判反|错题',query)):
                                            result['answer']+='\n\n'+attempted_steps(found)
                                            navigation['private_steps_displayed']=True
                                    result={**result,'related_learning_notes':navigation['items'],
                                        'answer':result['answer']+'\n'+related_markdown(navigation['items'],review_links=notes_review_enabled)}
                            if (study_trail is not None and not allow_codex and learning_mode=='recall'
                                    and not navigation['items'] and navigation['status'] in ('cache_missing','complete')):
                                from .learning import lookup_note
                                if lookup_note(query):
                                    recent=note_search.recent_excerpts(personal_context['owner_id'],selected_engine.index,
                                        exclude_trace_id=result.get('trace_id'),limit=notes_recall_policy['limit'],
                                        budget_seconds=notes_recall_policy['budget_seconds'])
                                    navigation['manual_recent_count']=len(recent)
                                    if recent:
                                        result['answer']+='\n'+related_markdown(recent,review_links=notes_review_enabled,recent=True)
                                    else:
                                        result['answer']+='\n\n当前资料范围内没有找到可供选择的记录。可以补充关键词或原题。'
                        except Exception as error:
                            navigation={'status':'unavailable','items':[],'error_type':type(error).__name__}
                        endpoint_outcome['note_recall']=navigation
                        if getattr(engine,'work_root',None) is not None:
                            try:
                                folder=Path(engine.work_root)/'workspace/data/rag/note_recall';folder.mkdir(parents=True,exist_ok=True)
                                write_json(folder/(uuid.uuid4().hex+'.json'),{'trace_id':result.get('trace_id'),
                                    'query':query,**navigation})
                            except OSError:self.log_error('Related-note audit unavailable')
                    if (verified and history_bearing and open_references and not allow_codex
                            and note_search is not None and learning_mode!='quiz' and not attachments and not document_ids):
                        try:
                            from .note_search import reference_links
                            ref=study_trail.reference(personal_context)
                            links=reference_links(note_search,personal_context['owner_id'],selected_engine,ref,
                                budget=notes_recall_policy['budget_seconds'],review_links=notes_review_enabled,query=query,
                                context=conversation)
                            if links:
                                if learning_mode=='source_navigation':
                                    result['answer']='以下入口分别指向复习卡和教材。核对结论时以原书为准。'
                                    result['status']='partial'
                                result['answer']+=links
                                endpoint_outcome['verified_reference_links']=True
                        except (OSError,KeyError,ValueError,TypeError,AttributeError,sqlite3.Error) as err:
                            endpoint_outcome['reference_error']=type(err).__name__
                    self.json_response(200,result)
            except RuntimeExitUnconfirmed as error:
                quarantined.set()
                endpoint_outcome.update(status='runtime_exit_unconfirmed',error_type=type(error).__name__)
                self.json_response(503,{'status':'error','answer':'后台尚未确认上次推理退出，已暂停新任务，请检查本地服务。'})
            except RequestCancelled as error:
                endpoint_outcome.update(status='cancelled',engine_trace_id=getattr(error,'trace_id',None) or endpoint_outcome.get('engine_trace_id'))
                self.json_response(200,{'status':'cancelled','answer':'本次回答已取消。',
                    'trace_id':endpoint_outcome.get('engine_trace_id'),
                    **RUNTIME_CONTROL})
            except Exception as error:
                endpoint_outcome.update(status='failed',error_type=type(error).__name__,engine_trace_id=getattr(error,'trace_id',None))
                # The complete private failure trace is saved by engine.chat().
                self.log_error('RAG request failed: %s',type(error).__name__)
                self.json_response(200,{'status':'error','answer':'本地检索或回答未通过核验，本次没有生成可靠的教材答案。请稍后重试。','error_type':type(error).__name__,'trace_id':getattr(error,'trace_id',None)})
            finally:
                try:
                    cancellations.finish(token)
                    if token is not None and getattr(engine,'work_root',None) is not None:
                        # Separate append-only endpoint audit covers cancellation
                        # before engine.chat and after its immutable trace saved.
                        folder=Path(engine.work_root)/'workspace/data/rag/cancellation_outcomes'
                        folder.mkdir(parents=True,exist_ok=True)
                        write_json(folder/(token.request_id+'_'+uuid.uuid4().hex+'.json'),
                            {**endpoint_outcome,'request_id':token.request_id,
                             **({'unpersisted_stage_audits':completed_audits(token)} if completed_audits(token) else {}),
                             **RUNTIME_CONTROL})
                        release_completed_audits(token)
                finally:
                    if token is not None and token.runtime_exit_uncertain:quarantined.set()
                    if not quarantined.is_set():busy.release()
    return Handler


def _validate_storage_roots(library_root, temporary_root, notes_root):
    if library_root is None and (temporary_root is not None or notes_root is not None):
        raise ValueError('Temporary documents and learning notes require a registered library')
    paths = [Path(root).resolve() for root in (library_root, temporary_root, notes_root) if root is not None]
    for index, path in enumerate(paths):
        if any(path.is_relative_to(other) or other.is_relative_to(path) for other in paths[:index]):
            raise ValueError('Library, temporary documents, and learning notes storage must be separate')


def serve(engine,port, *, library_root=None, library_options=None, library_max_upload_bytes=MAX_UPLOAD_BYTES,serial_ollama=False,notes_root=None,notes_recall_policy=None,notes_review_enabled=False,temporary_documents_root=None,temporary_public_base_url='http://127.0.0.1/localmm/api/temporary-contexts',codex_enabled=True):
    _validate_storage_roots(library_root, temporary_documents_root, notes_root)
    notes = NotesStore(notes_root) if notes_root is not None else None
    # Assets are allowlisted by this engine instance, so links must use its port.
    access=None
    if library_root is not None:
        from .operator_access import OperatorAccess
        access=OperatorAccess.load(engine.work_root)
    engine.asset_base_url=(temporary_public_base_url.rsplit('/',1)[0]+'/resources' if access
                           else f'http://127.0.0.1:{port}')
    engine.runtime_identity['http']={'port':port,'asset_base_url':engine.asset_base_url}
    busy=threading.Lock()
    catalog=None
    explicit_catalog=getattr(getattr(engine,'fallback',None),'catalog',None)
    if getattr(engine,'library_only',False) and explicit_catalog is None:
        codex_enabled=False
    if codex_enabled:
        catalog=explicit_catalog if explicit_catalog is not None else CodexCatalog(getattr(engine,'work_root',Path('.')))
    runtime, api, books = None, None, None
    temporary=None;temporary_api=None
    options = dict(library_options or {})
    mineru_url = options.get('mineru_url', 'http://127.0.0.1:8000')
    if library_root is not None:
        from .library_store import LibraryStore
        from .library_runtime import LibraryRuntime
        from .library_http import LibraryAPI
        from .book_runtime import BookRuntime
        formats={'csv','pdf'} if callable(options.get('native_pdf_renderer')) else {'pdf'}
        if callable(options.get('native_document_converter')):formats|={'docx','md'}
        store = LibraryStore(Path(library_root),supported_extensions=formats,max_upload_bytes=library_max_upload_bytes)
        from .library_removal import cleanup_removed
        cleanup_removed(store)
        runtime = LibraryRuntime(store, engine.work_root, busy, **options)
        api, books = LibraryAPI(runtime), BookRuntime(engine, store, asset_base_url=engine.asset_base_url)
        runtime.start()
    if temporary_documents_root is not None:
        root = Path(temporary_documents_root).resolve()
        from .temporary_documents import TemporaryDocuments
        from .temporary_http import TemporaryDocumentAPI
        try:
            temporary=TemporaryDocuments(root,engine.work_root,busy,options=options,book_runtime=books,public_base_url=temporary_public_base_url)
            temporary.worker.start();temporary_api=TemporaryDocumentAPI(temporary)
        except BaseException:
            if temporary is not None:temporary.worker.stop()
            if runtime is not None:runtime.stop()
            raise
    attachments=AttachmentStore(engine.work_root/'workspace/data/chat_attachments') if getattr(engine,'work_root',None) else None
    handler = make_handler(engine, busy, catalog, library_api=api, book_runtime=books, mineru_url=mineru_url,attachment_store=attachments,serial_ollama=serial_ollama,notes_store=notes,notes_recall_policy=notes_recall_policy,notes_review_enabled=notes_review_enabled,temporary_api=temporary_api,codex_enabled=codex_enabled,access=access)

    # Never widen to 0.0.0.0: Docker Desktop reaches this via its host proxy.
    server = None
    try:
        server=ThreadingHTTPServer(('127.0.0.1',port),handler)
        server.daemon_threads=True
        print(f'LocalMM RAG ready at http://127.0.0.1:{port}; one GPU request at a time',flush=True)
        server.serve_forever()
    except KeyboardInterrupt:pass
    finally:
        if server is not None: server.server_close()
        if runtime is not None: runtime.stop()
        if temporary is not None:temporary.worker.stop()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work-root',type=Path,required=True)
    parser.add_argument('--book-root',type=Path)
    parser.add_argument('--source-pdf',type=Path)
    parser.add_argument('--source-annotations',type=Path)
    parser.add_argument('--port',type=int,default=8767)
    parser.add_argument('--model',default='qwen3.5:9b')
    parser.add_argument('--rescue-navigation',action='store_true',help='Experimental Codex page selection before fallback')
    parser.add_argument('--direct-uploaded-images',action='store_true',help='Show original user images before optional read-only page lookup; text fallback unchanged')
    parser.add_argument('--native-render-container',help='Opt in to bounded native CSV using an existing MinerU/DocVortex Docker container')
    parser.add_argument('--native-document-pandoc-root',type=Path,help='Explicit project-owned pinned Pandoc root for DOCX/MD native facts and generated PDF candidate views')
    parser.add_argument('--native-document-analysis-container',default='localmm-mineru-api',help='Existing local CPU PDF analysis container; no model recognition or package installation')
    parser.add_argument('--codex-retrieval-mode',choices=('legacy','bounded_v1'),default='legacy',help='Fixed legacy selection or bounded read-only host lookups')
    parser.add_argument('--time-budget',type=int,default=160,help='Shared per-question budget, seconds (30–540)')
    parser.add_argument('--keep-alive',default='2m',help='Project model residency per Ollama request; no system env change')
    parser.add_argument('--library-root',type=Path,help='Opt in to durable PDF uploads in a separate data directory')
    parser.add_argument('--notes-root', type=Path, help='Enable owner-bound learning notes, correction and related-note navigation in a separate directory')
    parser.add_argument('--temporary-documents-root',type=Path,help='Separate retained per-conversation document directory; requires library-root')
    parser.add_argument('--temporary-public-base-url',default='http://127.0.0.1/localmm/api/temporary-contexts',help='Authenticated Next source-view URL for this local deployment')
    parser.add_argument('--max-upload-bytes',type=int,default=MAX_UPLOAD_BYTES,help='Explicit project upload cap; does not alter parser/provider quotas')
    parser.add_argument('--mineru-url',default='http://127.0.0.1:8000')
    parser.add_argument('--pdfinfo-executable',type=Path)
    parser.add_argument('--pdftoppm-executable',type=Path)
    parser.add_argument('--allow-source-page-recovery',action='store_true',help='Record/render original PDF pages for parser visual blocks without image exports')
    parser.add_argument('--library-only',action='store_true',help='Start without any legacy/private default book; requires library-root and reranker-path')
    parser.add_argument('--codex-wsl-distro',help='Optional operator-owned WSL distribution; use all three Codex WSL settings')
    parser.add_argument('--codex-wsl-cli',help='Absolute path to the Codex executable in that distribution')
    parser.add_argument('--codex-wsl-home',help='Absolute path to the project Codex login directory in that distribution')
    parser.add_argument('--enable-public-lookup',action='store_true',help='Enable the approved no-evidence public concept fallback with the explicit Codex profile')
    parser.add_argument('--reranker-path',type=Path,help='Existing local reranker directory for library-only mode; no download')
    parser.add_argument('--generation-api',default='http://127.0.0.1:11436',help='Loopback generation API for library-only mode')
    parser.add_argument('--serial-ollama-cancel-fence',action='store_true',help='Enable local cleanup inference only after operator verifies OLLAMA_NUM_PARALLEL=1 for both APIs; otherwise uncertain cancellation quarantines new work')
    parser.add_argument('--embedding-api',default='http://127.0.0.1:11435',help='Loopback embedding API for library-only mode')
    parser.add_argument('--tools-root',type=Path,help='Existing parser-adapter/normalizer code directory, separate from user data')
    args=parser.parse_args()
    runtime_parts=(args.codex_wsl_distro,args.codex_wsl_cli,args.codex_wsl_home)
    runtime=None
    if any(part is not None for part in runtime_parts):
        if not args.library_only or not all(runtime_parts):
            parser.error('All three --codex-wsl-* settings require --library-only')
        from .codex_runtime import WslCodexRuntime
        try:runtime=WslCodexRuntime(*runtime_parts)
        except ValueError as error:parser.error(str(error))
    if args.enable_public_lookup and runtime is None:
        parser.error('--enable-public-lookup requires all three --codex-wsl-* settings')
    try:
        _validate_storage_roots(args.library_root, args.temporary_documents_root, args.notes_root)
    except ValueError as error:
        parser.error(str(error))
    options = {'mineru_url': args.mineru_url, 'allow_source_page_recovery': args.allow_source_page_recovery,
               'pdfinfo_executable': args.pdfinfo_executable, 'pdftoppm_executable': args.pdftoppm_executable}
    if args.native_render_container:
        if args.library_root is None:parser.error('--native-render-container requires --library-root')
        from .native_csv import DockerCsvRenderer
        try:options['native_pdf_renderer']=DockerCsvRenderer(container=args.native_render_container)
        except ValueError as error:parser.error(str(error))
    if args.native_document_pandoc_root is not None:
        if args.library_root is None:parser.error('--native-document-pandoc-root requires --library-root')
        from .document_converter import DockerDocumentConverter
        try:options['native_document_converter']=DockerDocumentConverter(pandoc_root=args.native_document_pandoc_root,
            analysis_container=args.native_document_analysis_container)
        except ValueError as error:parser.error(str(error))
    if args.library_only:
        if args.library_root is None or args.reranker_path is None or args.tools_root is None:
            parser.error('--library-only requires --library-root, --reranker-path and --tools-root')
        if not all((args.tools_root/name).is_file() for name in ('providers/mineru_http.py','normalize_mineru4.py')):
            parser.error('--tools-root must contain the parser provider and normalizer')
        if runtime is not None:
            try:
                args.work_root.mkdir(parents=True,exist_ok=True)
                runtime.preflight(args.work_root)
            except (ValueError,OSError) as error:parser.error(str(error))
        from .library_bootstrap import create_library_engine
        engine=create_library_engine(args.work_root,reranker_path=args.reranker_path,model=args.model,
            generation_api=args.generation_api,embedding_api=args.embedding_api,
            rescue_navigation=args.rescue_navigation,time_budget=args.time_budget,keep_alive=args.keep_alive,codex_retrieval_mode=args.codex_retrieval_mode,direct_uploaded_images=args.direct_uploaded_images,codex_runtime=runtime)
        options.update(tools_root=args.tools_root,embedding_api=args.embedding_api)
    else:
        if None in (args.book_root,args.source_pdf,args.source_annotations):
            parser.error('Use --library-only or supply --book-root, --source-pdf and --source-annotations')
        engine=RagEngine(args.work_root,book_root=args.book_root,source_pdf=args.source_pdf,
                         source_annotations=args.source_annotations,model=args.model,rescue_navigation=args.rescue_navigation,time_budget=args.time_budget,keep_alive=args.keep_alive,codex_retrieval_mode=args.codex_retrieval_mode,direct_uploaded_images=args.direct_uploaded_images)
        if args.tools_root is not None:options['tools_root']=args.tools_root
    if args.enable_public_lookup:
        from .public_chat import configure_public_lookup
        configure_public_lookup(engine,enabled=True)
    recall = {'threshold': 0.65, 'limit': 3, 'budget_seconds': 1} if args.notes_root is not None else None
    serve(engine,
          args.port, library_root=args.library_root, library_options=options, library_max_upload_bytes=args.max_upload_bytes,serial_ollama=args.serial_ollama_cancel_fence,
          notes_root=args.notes_root, notes_recall_policy=recall, notes_review_enabled=args.notes_root is not None,
          temporary_documents_root=args.temporary_documents_root,temporary_public_base_url=args.temporary_public_base_url,
          codex_enabled=not args.library_only or runtime is not None)


if __name__=='__main__':main()
