"""Fixed CPU-only PDF navigation worker, run in the existing parser container.

stdin is data created by the host; no uploaded code/path/URL is executed or read.
Facts stay in the native AST. All returned page numbers are candidate navigation.
"""
import base64
import hashlib
from io import BytesIO
import json
import sys
import unicodedata

from PIL import Image
from pypdf import PdfReader


def sha(value):return hashlib.sha256(value).hexdigest()
def compact(value):return ''.join(unicodedata.normalize('NFC',value).split())


def image_identity(data):
    with Image.open(BytesIO(data)) as image:
        if image.width*image.height>16_000_000 or getattr(image,'n_frames',1)!=1:
            raise ValueError('Image exceeds supported static-image budget')
        pixels=image.convert('RGBA')
        return {'encoded_sha256':sha(data),'rgba_sha256':sha(pixels.tobytes()),'size':list(pixels.size)}


def main():
    raw=sys.stdin.buffer.read(192*1024*1024+1)
    if len(raw)>192*1024*1024:raise ValueError('Native navigation input exceeds budget')
    request=json.loads(raw)
    pdf=base64.b64decode(request['pdf_base64'],validate=True)
    if not pdf.startswith(b'%PDF-') or sha(pdf)!=request['source_pdf_sha256']:
        raise ValueError('PDF bytes differ from declared view')
    reader=PdfReader(BytesIO(pdf),strict=True)
    if reader.is_encrypted or not 1<=len(reader.pages)<=1000:
        raise ValueError('Unsupported generated PDF page budget/encryption')
    page_text=[];draws=[];limitations=[]
    for number,page in enumerate(reader.pages,1):
        page_text.append(page.extract_text() or '')
        resources=page['/Resources'].get_object()
        objects=resources.get('/XObject',{})
        if hasattr(objects,'get_object'):objects=objects.get_object()
        content=page.get_contents();operations=content.operations if content is not None else []
        if len(operations)>100_000:raise ValueError('PDF operation budget exceeded')
        for operands,operator in operations:
            if operator==b'INLINE IMAGE':limitations.append({'page':number,'reason':'inline_image_not_supported'})
            if operator!=b'Do':continue
            name=operands[0];obj=objects[name].get_object()
            if obj.get('/Subtype')=='/Form':
                limitations.append({'page':number,'reason':'form_xobject_not_supported'});continue
            if obj.get('/Subtype')!='/Image':continue
            image=page.images[str(name)]
            draws.append({'page':number,'resource':str(name),**image_identity(image.data)})
    sources={}
    for alias,encoded in request['assets'].items():
        data=base64.b64decode(encoded,validate=True)
        if sha(data)!=alias:raise ValueError('Native image alias differs from bytes')
        identity=image_identity(data)
        matches=[item for item in draws if item['encoded_sha256']==identity['encoded_sha256']
                 or (item['rgba_sha256']==identity['rgba_sha256'] and item['size']==identity['size'])]
        sources[alias]={**identity,'candidate_pages':sorted({item['page'] for item in matches}),
            'draw_occurrences':len(matches),'instance_or_visibility_verified':False}
    records=request['records'];candidates={};states={}
    for record in records:
        pointer=record['ast_pointer'];kind=record['kind']
        if kind=='math':continue
        if kind=='image':
            candidates[pointer]=sources[record['asset_alias']]['candidate_pages']
            states[pointer]='drawn_asset_presence' if candidates[pointer] else 'image_not_matched_to_draw'
            continue
        segments=[compact(x) for x in record.get('segments',[record['text']]) if compact(x)]
        pages=[]
        for number,text in enumerate(page_text,1):
            text=compact(text);offset=0
            for segment in segments:
                found=text.find(segment,offset)
                if found<0:break
                offset=found+len(segment)
            else:
                if segments:pages.append(number)
        candidates[pointer]=pages
        states[pointer]='literal_navigation' if len(pages)==1 else 'ambiguous_or_unlocated_literal'
    for index,record in enumerate(records):
        if record['kind']!='math':continue
        neighbors=[]
        for indices in (range(index-1,-1,-1),range(index+1,len(records))):
            for j in indices:
                other=records[j]
                if other['kind'] in ('text','table','code','note') and candidates.get(other['ast_pointer']):
                    neighbors.append(set(candidates[other['ast_pointer']]));break
        common=set.intersection(*neighbors) if neighbors else set()
        candidates[record['ast_pointer']]=sorted(common if common else set.union(*neighbors) if neighbors else set())
        states[record['ast_pointer']]='needs_visual'
    result={'schema_version':'localmm.native-view-navigation.v1','source_pdf_sha256':sha(pdf),
        'source_ast_sha256':request['source_ast_sha256'],'page_count':len(reader.pages),
        'page_text':page_text,'page_candidates':candidates,'record_states':states,'images':sources,
        'drawn_images':draws,'limitations':limitations,'all_pages_candidates_only':True,
        'formula_visual_verified':False,'original_pagination_verified':False}
    sys.stdout.buffer.write(json.dumps(result,ensure_ascii=True).encode('utf-8'))


if __name__=='__main__':main()
