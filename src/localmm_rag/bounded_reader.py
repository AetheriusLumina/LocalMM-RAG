"""Host-controlled read-only navigation, not native CLI/MCP tool execution.

Full source pages remain local. Small navigation previews are explicitly not
evidence; complete source text and actual images are fetched only on request.
"""
from copy import deepcopy
import json
import math
from .indexing import tokenize
from .navigation import _excerpt

READER_INSTRUCTIONS='''先尝试根据已有完整E证据和实际附件回答，不固定先选页。
仅输出decision。action=answer时result必须符合原答案和upstream_review规则。
不足时可请求一次只读宿主动作：search(query)在本次已选择书籍的源页抽取文字和目录中检索；read_text(clue_ids)补入这些页的可绑定抽取全文；read_pages(clue_ids)同时补入全文和实际原页图片。每次最多3个已展示的线索ID。不得编造ID、路径或页码。
navigation是截短的定位线索，不是E或完整原文；没有匹配不能断言全书没有。完整原问题和全部原始E保留，禁止用草稿、预览或排名代替证据。用户原图必须查看。
最多2次补查和3次模型调用；navigation.lookups_remaining=0时必须给出answer结果，缺证则partial/insufficient/clarify，不能猜全。
本次actual_page_attachments/actual_user_image_attachments决定实际附图范围，先前请求或抽取文本不能冒充本次看过图片。条件、参考系、单位、比值分子/分母与适用范围先明确再推理；本地草稿可能写反，须独立核对。'''

def _object(properties):
    return {'type':'object','properties':properties,'required':list(properties),'additionalProperties':False}

def reader_schema(answer_schema,*,allow_lookups=True):
    """Keep anyOf below an object root; intermediate actions contain no answer."""
    choices=[_object({'action':{'type':'string','enum':['answer']},'result':deepcopy(answer_schema)})]
    if not allow_lookups:return _object({'decision':{'anyOf':choices}})
    choices.append(_object({'action':{'type':'string','enum':['search']},'query':{'type':'string'}}))
    for action in ('read_text','read_pages'):
        choices.append(_object({'action':{'type':'string','enum':[action]},
            'clue_ids':{'type':'array','items':{'type':'string'},'minItems':1,'maxItems':3}}))
    return _object({'decision':{'anyOf':choices}})

class ReadSession:
    """An immutable source catalog plus per-request seen-ID and budget state."""
    def __init__(self,index,context):
        self.index=index;self.context=deepcopy(context);self.catalog={};self.by_page={}
        self.visible=set();self.lookups=0;self.input_chars=0;self.audits=[]
        for clue in context.get('candidates',[]):
            key=(clue['book_id'],clue['pdf_page'])
            if key not in index.pages:raise ValueError('Clue not bound to selected source catalog')
            if key in self.by_page:continue
            if clue['id'] in self.catalog:raise ValueError('Duplicate navigation identity')
            self.catalog[clue['id']]=key;self.by_page[key]=clue['id']
        for n,key in enumerate(sorted(index.pages),1):
            if key not in self.by_page:
                ident='A'+str(n).zfill(4)
                if ident in self.catalog:raise ValueError('Catalog identity collision')
                self.catalog[ident]=key;self.by_page[key]=ident
        self.texts={};self.headings={}
        for ident,(book,page) in self.catalog.items():
            ids=index.pages[book,page]
            self.texts[ident]='\n\n'.join(dict.fromkeys(index.page_texts.get((cid,page),'') for cid in ids))
            self.headings[ident]='\n'.join(dict.fromkeys(index.page_catalog_texts.get((cid,page),'') for cid in ids))

    def _clue(self,ident,query=''):
        book,page=self.catalog[ident]
        return {'id':ident,'book_id':book,'pdf_page':page,
            'preview':_excerpt(self.texts[ident],query)['text'],
            'heading_preview':self.headings[ident][:180],'navigation_only':True}

    def initial(self,query=''):
        # A large first book cannot consume every initial clue slot.
        primary=self.context.get('primary_ids',[])
        ordered=list(dict.fromkeys([i for i in primary if i in self.catalog]+list(self.catalog)))
        groups={}
        for ident in ordered:groups.setdefault(self.catalog[ident][0],[]).append(ident)
        chosen=[]
        for depth in range(max(map(len,groups.values()),default=0)):
            for queue in groups.values():
                if depth<len(queue):chosen.append(queue[depth])
                if len(chosen)==8:break
            if len(chosen)==8:break
        self.visible.update(chosen)
        # Keep the same visible IDs and full local page text. Only locate the
        # preview near the current question, rather than always at page start.
        return {'clues':[self._clue(i,query) for i in chosen],'catalog_pages':len(self.catalog),
            'lookups_remaining':2-self.lookups,'scope':'Previews only; use host search/read for other selected-book pages. Not all related pages are known.'}

    def lookup(self,action,*,query=None,clue_ids=None):
        if self.lookups>=2:raise ValueError('Read lookup budget exhausted')
        if action=='search':
            if clue_ids is not None or not isinstance(query,str) or not query.strip() or len(query)>200:raise ValueError('Invalid source search')
            terms=set(tokenize(query));count=len(self.catalog)
            matches={term:{ident for ident in self.catalog if term in (self.texts[ident]+'\n'+self.headings[ident]).lower()}
                for term in terms}
            scores={ident:sum(math.log(1+(count+.5)/(len(ids)+.5)) for ids in matches.values() if ident in ids)
                for ident in self.catalog}
            ranked=sorted((i for i in scores if scores[i]>0),key=lambda i:(-scores[i],i))[:8]
            self.audits.append({'query':query,'terms':sorted(terms),'policy':'idf-weighted token presence over full page text/catalog',
                'all_page_scores':[{'id':i,'book_id':self.catalog[i][0],'pdf_page':self.catalog[i][1],
                    'score':scores[i],'rank':rank} for rank,i in enumerate(sorted(scores,key=lambda i:(-scores[i],i)),1)],
                'returned_ids':list(ranked)})
            self.visible.update(ranked);self.lookups+=1
            return {'clues':[self._clue(i,query) for i in ranked],'lookups_remaining':2-self.lookups,
                'scope':'Lexical source-page navigation; scores are not factual confidence or an exhaustive semantic recall guarantee.'}
        if action not in ('read_text','read_pages') or query is not None:raise ValueError('Unknown read-only action')
        if (not isinstance(clue_ids,list) or not 1<=len(clue_ids)<=3
                or any(not isinstance(i,str) or i not in self.visible for i in clue_ids)
                or len(set(clue_ids))!=len(clue_ids)):raise ValueError('Unknown, unseen or duplicate source page')
        self.lookups+=1
        return {'pages':[self.catalog[i] for i in clue_ids],'lookups_remaining':2-self.lookups}

    def encode(self,payload):
        """Fail closed rather than silently clipping original text/formulas."""
        value=json.dumps(payload,ensure_ascii=False,separators=(',',':'))
        if len(value)>50000 or self.input_chars+len(value)>120000:raise ValueError('Reader input character budget exhausted')
        self.input_chars+=len(value)
        return value
