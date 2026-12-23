"""Deterministic structural views, with no generated facts or gold-specific rules."""
from html.parser import HTMLParser
import re


class _Table(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows=[]
        self.row=None
        self.cell=None

    def handle_starttag(self, tag, attrs):
        attrs=dict(attrs)
        if tag=='tr':
            self.row=[]
        elif tag in ('td','th') and self.row is not None:
            self.cell={'parts':[],'rowspan':int(attrs.get('rowspan',1)),'colspan':int(attrs.get('colspan',1))}
        elif tag=='img' and self.cell is not None:
            self.cell['parts'].append('[原图:'+attrs.get('src','')+']')

    def handle_data(self, data):
        if self.cell is not None:
            self.cell['parts'].append(data)

    def handle_endtag(self, tag):
        if tag in ('td','th') and self.cell is not None:
            self.row.append(self.cell)
            self.cell=None
        elif tag=='tr' and self.row is not None:
            self.rows.append(self.row)
            self.row=None


def table_units(chunk):
    """Produce row AND column views; neither orientation is guessed as a header.

    A textbook may place labels vertically or horizontally. Keeping both views
    avoids hardcoding the layout of tables already present in the benchmark.
    Every unit returns to its original complete parent table for answering.
    """
    if not chunk.get('html'):
        return []
    parser=_Table();parser.feed(chunk['html'])
    grid={}
    for row_index,row in enumerate(parser.rows):
        col=0
        for cell in row:
            while (row_index,col) in grid:
                col+=1
            text=' '.join(''.join(cell['parts']).split())
            for dr in range(min(cell['rowspan'],100)):
                for dc in range(min(cell['colspan'],100)):
                    grid[row_index+dr,col+dc]=text
            col+=cell['colspan']
    if not grid:
        return []
    nr=max(r for r,c in grid)+1; nc=max(c for r,c in grid)+1
    caption=' '.join(chunk.get('captions') or [])
    result=[]
    for axis,total in [('row',nr),('column',nc)]:
        for n in range(total):
            cells=[grid.get((n,i) if axis=='row' else (i,n),'') for i in range(nc if axis=='row' else nr)]
            if any(cells):
                result.append({'unit_id':f"{chunk['chunk_id']}:{axis}{n+1}",'parent_id':chunk['chunk_id'],
                               'axis':axis,'position':n+1,'text':caption+'\n'+' | '.join(cells)})
    return result


def glossary_context(chunks, max_chars=6500):
    """Extract acronym neighbourhoods from retrieved text, with source IDs.

    The model receives source terms rather than an unrestricted vocabulary guess.
    This is bounded pseudo-relevance feedback, not a vetted standalone glossary.
    """
    parts=[]; used=0
    for chunk in chunks:
        text=chunk['semantic_text']
        matches=list(re.finditer(r'\b[A-Z][A-Z0-9]{1,7}\b',text))
        if not matches:
            continue
        spans=[]
        for match in matches:
            start=max(0,match.start()-65);end=min(len(text),match.end()+95)
            if spans and start<=spans[-1][1]:
                spans[-1]=(spans[-1][0],end)
            else:
                spans.append((start,end))
        excerpt=' … '.join(text[a:b].replace('\n',' ') for a,b in spans)[:550]
        part='['+chunk['chunk_id']+'] '+excerpt
        if used+len(part)>max_chars:
            continue
        parts.append(part);used+=len(part)
    return '\n'.join(parts)


def reference_graph(chunks):
    """Caption-defined figures/tables are targets; mentions alone are not targets."""
    graph={}
    for chunk in chunks:
        for caption in chunk.get('captions',[]):
            for match in re.finditer(r'([图表])\s*(\d+(?:[.．]\d+)+)',caption):
                reference=match[1]+match[2].replace('．','.')
                graph.setdefault(reference,[])
                if chunk['chunk_id'] not in graph[reference]:graph[reference].append(chunk['chunk_id'])
    return graph


def expand_references(seed_ids,chunks,graph,max_add=4):
    """One-hop reference traversal, with auditable edges and a finite budget."""
    ids=list(dict.fromkeys(seed_ids));edges=[];added=0
    for cid in list(ids):
        source=chunks[cid]
        for reference in (source.get('table_ids') or [])+(source.get('figure_ids') or []):
            for target in graph.get(reference,[]):
                # A same-numbered figure is only a target in its own book and
                # version; legacy chunks without version metadata still work.
                target_chunk=chunks[target]
                if (source.get('book_id'),source.get('version'))!=(target_chunk.get('book_id'),target_chunk.get('version')):
                    continue
                if target in ids or added>=max_add:continue
                ids.append(target);added+=1
                edges.append({'from':cid,'reference':reference,'to':target})
    return ids,edges
