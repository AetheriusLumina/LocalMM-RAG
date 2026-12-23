"""Bounded host loop around the existing fixed-evidence Codex CLI runner."""
from copy import deepcopy
import json
import time
from .attachments import append_user_images,USER_IMAGE_INSTRUCTIONS
from .bounded_reader import ReadSession,reader_schema,READER_INSTRUCTIONS
from .evidence import normalize_attachment_links,validate_answer
from .navigation import NavigationIndex
from .rescue import append_page_evidence
from .upstream import CODEX_REVIEW_INSTRUCTIONS,codex_review_schema,validate_upstream_review
from .scientific_review import scientific_schema,materialize_scientific_answer,SCIENTIFIC_INSTRUCTIONS

def bind_page_evidence(assets,bundle,book_bound):
    """A fetched page can support new E text; never cross a book/version."""
    return [{**a,'evidence_ids':[e['id'] for e in bundle if e.get('source_kind')!='user_upload'
        and e['pdf_pages'][0]<=a['pdf_page']<=e['pdf_pages'][1]
        and (not book_bound or a.get('book_ref') is not None and e.get('book_ref')==a['book_ref'])]}
        for a in assets]

def run_reader(engine,query,original_query,retrieval,bundle,draft,record,deadline,
               answer_system,answer_schema,attachments,empty_library):
    """No unconditional planner: read existing material, then look up if needed.

    The CLI still cannot execute project tools. Only validated structured actions
    are interpreted by this host, with the same book/page and asset guards.
    """
    navigation_error=None;original_context=None
    try:
        if empty_library:
            context={'candidates':[],'primary_ids':[]};index=NavigationIndex([])
        else:
            context=engine._navigation_context(query,retrieval);index=engine.navigation
        # Retain the exact private builder output even if session identity
        # validation rejects one clue. It is not sent as usable navigation.
        original_context=deepcopy(context)
        session=ReadSession(index,context)
    except (ValueError,RuntimeError,OSError) as error:
        # A damaged optional catalog must not discard complete original E or
        # actual images. Cancellation is a BaseException and is not caught.
        navigation_error=f'{type(error).__name__}: {error}'
        context={'candidates':[],'primary_ids':[]};index=NavigationIndex([])
        session=ReadSession(index,context)
    navigation=session.initial(query)
    state={'mode':'bounded_v1','full_navigation_context':original_context if original_context is not None else context,
        'catalog_manifest':{i:{'book_id':key[0],'pdf_page':key[1]} for i,key in session.catalog.items()},
        'calls':[],'actions':[],'lookup_audits':session.audits,'input_character_budget':120000}
    record['bounded_reader']=state
    if navigation_error:state['navigation_error']=navigation_error
    record['rescue']={'mode':'bounded_direct_then_read_only_lookup'}
    record['codex_local_draft']=draft
    record['fallback_reason']='visual_reading' if record['routing']['requires_visual'] else (
        'requested_inference_audit' if record['routing'].get('inference_audit') else 'local_unresolved')
    assets=[] if empty_library else engine._existing_rescue_assets(bundle,record,deadline)
    if attachments:bundle,user_assets=append_user_images(bundle,attachments)
    else:user_assets=[]
    record['user_images']=[{k:v for k,v in a.items() if k!='path'} for a in user_assets]
    read_pages=set()
    for turn in range(3):
        # Reserve a later synthesis turn before offering another lookup. When
        # no source catalog/time remains, require a candid final answer from E
        # instead of inviting a lookup that the host cannot finish.
        can_lookup=(bool(session.catalog) and session.lookups<2 and turn<2
                    and (deadline is None or deadline-time.monotonic()>=120))
        navigation={**navigation,'lookups_remaining':2-session.lookups if can_lookup else 0}
        assets=bind_page_evidence(assets,bundle,bool(getattr(engine,'book_profiles',None)))
        assets=[{**a,'attachment_number':n+len(user_assets)} for n,a in enumerate(assets,1)]
        record['images']=[{k:v for k,v in a.items() if k!='path'} for a in assets]
        for evidence in bundle:
            evidence['attached_pdf_pages']=sorted({a['pdf_page'] for a in assets if evidence['id'] in a.get('evidence_ids',[])})
        record['codex_evidence']=bundle
        payload={'question':query,'original_question':original_query,'evidence':bundle,
            'query_ambiguity':retrieval['plan'].get('ambiguity',''),
            'actual_page_attachments':record['images'],'local_draft':draft,
            'navigation':navigation,'validated_lookup_history':state['actions'],
            **({'actual_user_image_attachments':record['user_images']} if attachments else {}),
            **({'unverified_conversation_intent':record['conversation_input']} if attachments and record.get('conversation_input') is not None else {})}
        user=session.encode(payload)
        state['input_chars_total']=session.input_chars;record['codex_final_input_chars']=len(user)
        allowed=[e['id'] for e in bundle]
        review_schema=codex_review_schema(answer_schema,allowed)
        if record.get('scientific_review_enabled'):review_schema=scientific_schema(review_schema,allowed)
        schema=reader_schema(review_schema,allow_lookups=can_lookup)
        sent=user_assets+assets
        try:
            trace=engine.fallback.generate(answer_system+'\n'+CODEX_REVIEW_INSTRUCTIONS+'\n'+READER_INSTRUCTIONS+
                (USER_IMAGE_INSTRUCTIONS if attachments else '')+
                ('\n'+SCIENTIFIC_INSTRUCTIONS if record.get('scientific_review_enabled') else ''),user,schema,sent,deadline=deadline,choice=record.get('codex_choice'))
        except BaseException as error:
            # Count attempted online work, including refusals/timeouts, rather
            # than reporting zero calls merely because no result completed.
            state['calls'].append(getattr(error,'codex_trace',{'error_type':type(error).__name__,'requires_network':True}))
            state['model_calls_attempted']=len(state['calls'])
            raise
        state['calls'].append(trace);record['generation']=trace
        raw=json.loads(trace['content'])
        if not isinstance(raw,dict) or set(raw)!={'decision'} or not isinstance(raw['decision'],dict):raise ValueError('Invalid reader decision')
        decision=raw['decision'];action=decision.get('action')
        if action=='answer':
            if set(decision)!={'action','result'}:raise ValueError('Invalid reader result fields')
            command=trace.get('command',[])
            paths=[command[n+1] for n,arg in enumerate(command[:-1]) if arg=='--image']
            result,presentation=normalize_attachment_links(decision['result'],paths if len(paths)==len(sent) else [])
            if record.get('scientific_review_enabled'):
                record['scientific_review']=deepcopy(result.get('scientific_review'))
                result,record['scientific_status_guard']=materialize_scientific_answer(result,allowed)
            record['presentation_normalization']=presentation
            answer=validate_answer(result,allowed)
            record['upstream_review']=validate_upstream_review(result.get('upstream_review'),allowed,answer['evidence_ids'],
                record.get('scientific_status_guard',{}).get('model_status',answer['status']),draft is not None)
            state.update(completed=True,model_calls=len(state['calls']),lookups=session.lookups)
            return answer,bundle
        if not can_lookup or deadline is not None and deadline-time.monotonic()<60:
            raise TimeoutError('Read lookup budget/time exhausted; intermediate result not delivered')
        if action=='search' and set(decision)=={'action','query'}:
            result=session.lookup(action,query=decision['query'])
            visible={c['id']:c for c in navigation['clues']}
            visible.update({c['id']:c for c in result['clues']})
            navigation={**navigation,'clues':list(visible.values()),'last_search':result,
                'lookups_remaining':result['lookups_remaining']}
        elif action in ('read_text','read_pages') and set(decision)=={'action','clue_ids'}:
            result=session.lookup(action,clue_ids=decision['clue_ids']);pages=result['pages']
            new=[key for key in pages if key not in read_pages]
            enriched=append_page_evidence(bundle,index,new)
            for item,(ref,page) in zip(enriched[len(bundle):],new):
                if getattr(engine,'book_profiles',None):item.update(engine._profile_evidence(engine.book_profiles[ref]))
                item['reading_scope']='Available full source-bound extracted page text; empty/unbound text is not proof of a blank page. Pixels separate.'
            bundle=enriched;read_pages.update(new)
            # Preserve newly obtained text even if rendering or a later model
            # call fails. Historical images are not labelled current images.
            record['codex_evidence']=bundle
            if action=='read_pages':
                requested=pages if getattr(engine,'book_profiles',None) else [page for ref,page in pages]
                assets=engine._render_pages(requested,bundle,deadline=deadline-45 if deadline else None)
            navigation={**navigation,'lookups_remaining':result['lookups_remaining'],
                'last_read':{'action':action,'clue_ids':decision['clue_ids']}}
        else:raise ValueError('Unknown or invalid read-only action')
        state['actions'].append(decision)
    raise ValueError('Reader exhausted without a final answer')
