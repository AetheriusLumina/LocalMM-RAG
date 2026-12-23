"""Fixed stdin-only CSV rendering worker for the existing MinerU container.

Executed as code by DockerCsvRenderer, with an independent container-side
timeout. No host paths, imports from uploaded files, or external asset resolver.
"""
import json
import sys
from html.parser import HTMLParser

def main():
    raw=sys.stdin.buffer.read(8*1024*1024+1)
    if len(raw)>8*1024*1024:raise ValueError('Render input limit exceeded')
    value=json.loads(raw)
    pages=value.get('pages',[])
    if value.get('metadata',{}).get('file_suffix')!='csv' or len(pages)!=1:raise ValueError('Only bounded CSV rendering is configured')
    blocks=pages[0].get('blocks',[])
    if len(blocks)!=1 or blocks[0].get('type')!='table':raise ValueError('Expected one CSV table')
    content=blocks[0].get('content',[])
    if len(content)!=1 or content[0].get('type')!='table_body':raise ValueError('Unexpected CSV assets')
    class PlainTable(HTMLParser):
        def handle_starttag(self,tag,attrs):
            if attrs or tag not in ('table','tr','td','th','thead','tbody','tfoot','br'):raise ValueError('External resource markup rejected')
    check=PlainTable();check.feed(content[0]['content']);check.close()
    # Layout extensions are parser metadata, not permission to read files.
    # Preserve them in host raw results but render only this complete table.
    producer=value.get('metadata',{}).get('producer',{})
    value={'metadata':{'file_suffix':'csv','producer':{key:producer.get(key) for key in ('name','version')},
            'document':{'page_count':1,'page_count_kind':'logical'}},
        'schema':'docvortex.middle','schema_version':'2.0','is_full_document':True,'extensions':{},
        'pages':[{'page_idx':0,'blocks':[{'type':'table','index':0,
            'content':[{'type':'table_body','index':0,'content':content[0]['content']}]}]}]}
    from mineru.types import MiddleJson
    from mineru.render import render_pdf,PdfLayout
    pdf=render_pdf(MiddleJson.from_json(json.dumps(value)),layout=PdfLayout.REFLOW)
    sys.stdout.buffer.write(pdf)

if __name__=='__main__':main()
