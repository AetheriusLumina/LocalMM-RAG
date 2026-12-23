"""Source-bound navigation clues, kept separate from verified answer evidence.

This optional view does not replace the default retriever or decide whether a
question has an answer. Scores stay on their original scales. No model, gold
labels, image decoding, filesystem search or network calls are used here.
"""
from html.parser import HTMLParser
import hashlib
import math
import re

from .indexing import tokenize
from .structure import reference_graph


class _HTMLText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts=[]

    def handle_data(self,data):
        self.parts.append(data)


def _metadata_text(chunk):
    """A derived catalog view; it is never mislabeled as original body text."""
    parser=_HTMLText();parser.feed(chunk.get('html') or '')
    parts=list(chunk.get('heading_path') or [])+list(chunk.get('captions') or [])
    parts+=parser.parts
    return '\n'.join(dict.fromkeys(p.strip() for p in parts if p.strip()))


def _source_pages(chunk):
    start,end=chunk.get('pdf_page_start'),chunk.get('pdf_page_end')
    if type(start) is not int or type(end) is not int or start<1 or end<start:
        raise ValueError('Invalid source PDF page span')
    if chunk.get('locator_kind')=='rendered_pdf_candidates':
        pages=chunk.get('candidate_pdf_pages')
        if (not isinstance(pages,list) or not pages or len(set(pages))!=len(pages)
                or any(type(page) is not int or not start<=page<=end for page in pages)):
            raise ValueError('Invalid candidate PDF page list')
        return sorted(pages)
    blocks=chunk.get('source_blocks') or []
    # A span can contain gaps. Only actual source blocks establish a page.
    pages={b.get('pdf_page') for b in blocks} if blocks else ({start} if start==end else set())
    if not pages or any(type(p) is not int or not start<=p<=end for p in pages):
        raise ValueError('Source block page differs from declared PDF span')
    return sorted(pages)


def _bound_page_texts(chunk,pages):
    """Recover the v2 block concatenation only when every original hash agrees.

    A whole multi-page chunk cannot serve as a single-page excerpt. Unknown
    layouts fail closed to empty excerpts; source spans remain available.
    """
    if chunk.get('locator_kind')=='rendered_pdf_candidates':return {}
    if len(pages)==1:return {pages[0]:chunk.get('semantic_text','')}
    text=chunk.get('text');cursor=0;parts={p:[] for p in pages}
    if not isinstance(text,str):return {}
    for block in chunk.get('source_blocks') or []:
        span=block.get('text_span');expected=block.get('text_sha256')
        if not isinstance(span,list) or len(span)!=2 or span[0]!=0 or type(span[1]) is not int or span[1]<0 or not expected:return {}
        length=span[1]
        if length and cursor:
            if text[cursor:cursor+2]!='\n\n':return {}
            cursor+=2
        value=text[cursor:cursor+length]
        if hashlib.sha256(value.encode('utf-8')).hexdigest()!=expected:return {}
        cursor+=length
        if value:parts[block['pdf_page']].append(value)
    if cursor!=len(text):return {}
    return {p:'\n\n'.join(values) for p,values in parts.items()}


def _excerpt(text,query):
    terms=tokenize(query)
    lower=text.lower()
    positions=[lower.find(term.lower()) for term in terms if len(term)>=2 and term.lower() in lower]
    start=max(0,min(positions)-60) if positions else 0
    end=min(len(text),start+260)
    return {'text':text[start:end],'start':start,'end':end}


class NavigationIndex:
    def __init__(self,chunks, *, source_document=None, source_book_id=None):
        chunks=list(chunks)
        self.source_heading_audit=None
        if source_document is not None:
            from .source_navigation import heading_navigation_rows
            headings,self.source_heading_audit=heading_navigation_rows(source_document,source_book_id)
            expected=self.source_heading_audit['navigation_book_id']
            if any(c.get('book_id')!=expected for c in chunks):
                raise ValueError('Heading document differs from navigation chunks')
            chunks=chunks+headings
        self.pages={};self.chunks={};self.chunk_pages={};self.catalog_texts={}
        self.page_texts={};self.page_catalog_texts={};self.unbound_cross_page_chunks=[]
        books={}
        for chunk in chunks:
            cid,book=chunk.get('chunk_id'),chunk.get('book_id')
            if not isinstance(cid,str) or not cid or cid in self.chunks or not isinstance(book,str) or not book:
                raise ValueError('Missing/duplicate source identity')
            pages=_source_pages(chunk)
            self.chunks[cid]=chunk;self.chunk_pages[cid]=[(book,p) for p in pages]
            self.catalog_texts[cid]=_metadata_text(chunk)
            bound=_bound_page_texts(chunk,pages)
            if len(pages)>1 and not bound:self.unbound_cross_page_chunks.append(cid)
            books.setdefault(book,[]).append(chunk)
            for page in pages:
                self.pages.setdefault((book,page),[]).append(cid)
                self.page_texts[cid,page]=bound.get(page,'')
                # Cross-page captions/HTML have no block-level text binding here.
                # Keep the chapter context, but do not copy visual labels to every page.
                self.page_catalog_texts[cid,page]=self.catalog_texts[cid] if len(pages)==1 else _metadata_text(
                    {**chunk,'captions':[],'html':None})
        self.references={(book,ref):ids for book,rows in books.items() for ref,ids in reference_graph(rows).items()}
        self.catalog_keys=[];self.catalog_documents=[]
        for key,ids in sorted(self.pages.items()):
            text='\n'.join(dict.fromkeys(self.page_catalog_texts[cid,key[1]] for cid in ids if self.page_catalog_texts[cid,key[1]]))
            if text:self.catalog_keys.append(key);self.catalog_documents.append(text)
        self.catalog_tokens=[tokenize(text) for text in self.catalog_documents]
        if self.catalog_tokens and any(self.catalog_tokens):
            from rank_bm25 import BM25Okapi
            self.catalog_bm25=BM25Okapi(self.catalog_tokens,k1=1.5,b=.75)
        else:self.catalog_bm25=None

    def preview_text(self,cid,page):
        chunk=self.chunks[cid]
        if chunk.get('locator_kind')=='rendered_pdf_candidates':return chunk.get('semantic_text','')
        return self.page_texts[cid,page]

    def build_packet(self,query,routes,seed_ids,limit=8,*,use_catalog=True,use_references=True):
        """Return at most eight unique single-page clues and a complete audit.

        Route rank is not correctness probability. Reference/catalog/Dense/BM25/
        seed queues receive turns, so one long chapter cannot occupy all slots
        simply by repeating the same page. Consumers must read actual pages.
        """
        if not isinstance(query,str) or not query.strip() or len(query)>4000 or type(limit) is not int or not 1<=limit<=8:
            raise ValueError('Invalid navigation query or page budget')
        queues={r:[] for r in ('reference','catalog','dense','bm25','seed')}
        reasons={};catalog_scores=[]

        def add(route,cid,reason):
            if cid not in self.chunks:raise ValueError('Navigation refers to an unknown source chunk')
            for key in self.chunk_pages[cid]:
                if key not in queues[route]:queues[route].append(key)
                reasons.setdefault(key,[]).append({'route':route,'chunk_id':cid,**reason})

        for rank,cid in enumerate(dict.fromkeys(seed_ids),1):
            if cid not in self.chunks:raise ValueError('Unknown seed source')
            source=self.chunks[cid]
            for ref in ((source.get('table_ids') or [])+(source.get('figure_ids') or []) if use_references else []):
                for target in self.references.get((source['book_id'],ref),[]):
                    add('reference',target,{'rank':rank,'reference':ref,'from_chunk_id':cid})
            add('seed',cid,{'rank':rank})
        for route in ('dense','bm25'):
            for rank,row in enumerate(routes.get(route,[]),1):
                score=row.get('score')
                if not isinstance(score,(float,int)) or not math.isfinite(score):raise ValueError('Invalid navigation source score')
                if row.get('chunk_id') not in self.chunks:raise ValueError('Unknown ranked source')
                if route=='bm25' and score<=0:continue
                add(route,row['chunk_id'],{'rank':rank,'score':float(score)})
        if use_catalog and self.catalog_bm25 is not None:
            scores=self.catalog_bm25.get_scores(tokenize(query))
            order=sorted(range(len(scores)),key=lambda i:(-float(scores[i]),self.catalog_keys[i]))
            for rank,i in enumerate(order,1):
                key=self.catalog_keys[i];score=float(scores[i])
                catalog_scores.append({'book_id':key[0],'pdf_page':key[1],'rank':rank,'score':score})
                # Okapi can have negative IDF in tiny catalogs. Literal overlap,
                # not score sign, establishes that there is a lexical clue.
                terms=set(tokenize(query))
                if not terms&set(self.catalog_tokens[i]):continue
                # Select a source-bearing catalog excerpt on this exact page.
                cid=max(self.pages[key],key=lambda c:len(terms&set(tokenize(self.page_catalog_texts[c,key[1]]))))
                if key not in queues['catalog']:queues['catalog'].append(key)
                reasons.setdefault(key,[]).append({'route':'catalog','chunk_id':cid,'rank':rank,'score':score})
        selected=[];offsets={r:0 for r in queues}
        while len(selected)<limit:
            before=len(selected)
            for route,queue in queues.items():
                while offsets[route]<len(queue) and queue[offsets[route]] in selected:offsets[route]+=1
                if offsets[route]<len(queue):
                    selected.append(queue[offsets[route]]);offsets[route]+=1
                if len(selected)==limit:break
            if len(selected)==before:break
        cards=[]
        for number,key in enumerate(selected,1):
            why=reasons[key];representative=why[0]['chunk_id'];chunk=self.chunks[representative]
            field='catalog_text' if why[0]['route']=='catalog' else 'semantic_text'
            text=self.page_catalog_texts[representative,key[1]] if field=='catalog_text' else self.page_texts[representative,key[1]]
            if chunk.get('locator_kind')=='rendered_pdf_candidates':
                field='native_unbound_candidate_excerpt';text=self.preview_text(representative,key[1])
            if field=='semantic_text' and len(self.chunk_pages[representative])>1:field='hash_bound_page_text'
            excerpt=_excerpt(text,query)|{'chunk_id':representative,'field':field,
                'pdf_span':[chunk['pdf_page_start'],chunk['pdf_page_end']],
                'source_pages':[key[1]] if text else [],
                'source_block_ids':[b.get('block_id') for b in chunk.get('source_blocks') or [] if b['pdf_page']==key[1] and b.get('block_id')]}
            compact=list({r['route']:next(w for w in why if w['route']==r['route']) for r in why}.values())
            cards.append({'id':f'P{number:02d}','book_id':key[0],'pdf_page':key[1],'printed_page':None,
                'chapter_paths':list(dict.fromkeys(tuple(self.chunks[c].get('heading_path') or []) for c in self.pages[key])),
                'captions':list(dict.fromkeys(t for c in self.pages[key] for t in self.chunks[c].get('captions') or [])),
                'has_image_in_source_chunk':any(self.chunks[c].get('image_paths') for c in self.pages[key]),
                'visually_read':False,'excerpt':excerpt,'reasons':compact})
            if chunk.get('locator_kind')=='rendered_pdf_candidates':
                cards[-1].update(locator_kind='rendered_pdf_candidates',locator_status='candidate_only',
                    candidate_pdf_pages=list(chunk['candidate_pdf_pages']))
                excerpt.update(source_pages=[],candidate_pdf_pages=list(chunk['candidate_pdf_pages']))
                excerpt['source_block_ids']=[b['block_id'] for b in chunk.get('source_blocks',[]) if b.get('block_id')]
        return {'navigation_only':True,'cards':cards,'audit':{'catalog_all_scores':catalog_scores,
            'selected_page_source_reasons':[{'book_id':key[0],'pdf_page':key[1],'reasons':reasons[key]} for key in selected],
            'route_page_orders':{route:[{'book_id':k[0],'pdf_page':k[1]} for k in keys] for route,keys in queues.items()},
            'policy':'round-robin reference/catalog/dense/bm25/seed; unique single pages; no summed scores',
            'page_budget':limit,'use_catalog':use_catalog,'use_references':use_references}}

    def export_catalog(self):
        """Private reproducibility artifact; contains source text, never public."""
        return {'pages':[{'book_id':key[0],'pdf_page':key[1],'chunk_ids':ids} for key,ids in sorted(self.pages.items())],
            'derived_catalog_text_by_chunk':self.catalog_texts,'catalog_keys':self.catalog_keys,
            'catalog_documents':self.catalog_documents,'catalog_tokens':self.catalog_tokens,
            'page_bound_views':[{'chunk_id':cid,'pdf_page':page,'body_text':text,'catalog_text':self.page_catalog_texts[cid,page]}
                for (cid,page),text in self.page_texts.items()],
            'unbound_cross_page_chunks':self.unbound_cross_page_chunks}
