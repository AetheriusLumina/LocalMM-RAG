"""Render original PDF pages without modifying the source or losing footnotes."""
import json
from pathlib import Path
import shutil
import subprocess
from .evidence import checked_asset_bytes
from .indexing import sha256_file,write_json,remaining_timeout


def figure_rect(box,width,height):
    """Convert one normalized parser box to pixels. Reject full pages and tiny marks."""
    import math
    if (not isinstance(box,(list,tuple)) or len(box)!=4
            or not all(type(x) in (int,float) and math.isfinite(x) and 0<=x<=1 for x in box)):
        return None
    x0,y0,x1,y1=box
    if not (.06<=x1-x0<=.98 and .05<=y1-y0<=.80 and (x1-x0)*(y1-y0)<=.60):
        return None
    left,top=math.ceil(x0*width),math.ceil(y0*height)
    dx,dy=int(x1*width)-left,int(y1*height)-top
    return (left,top,dx,dy) if dx>=60 and dy>=60 else None


def exercise_region(profile,page,chunks,deadline):
    """Render one registered figure region, excluding the surrounding worked explanation."""
    import struct,uuid
    src=Path(profile['source_path'])
    original=Path(page['path'])
    if (profile['source_sha256']!=page['source_pdf_sha256'] or profile['book_ref']!=page['book_ref']
            or sha256_file(src)!=profile['source_sha256']):
        raise ValueError('Exercise source changed')
    raw=checked_asset_bytes(original,page['sha256'])
    if raw[:8]!=b'\x89PNG\r\n\x1a\n' or raw[12:16]!=b'IHDR':
        raise ValueError('Expected rendered PNG')
    dimensions=struct.unpack('>II',raw[16:24])
    number=page['pdf_page']
    choices=[]
    for c in chunks:
        if (c.get('book_ref')!=page['book_ref'] or c.get('source_sha256')!=page['source_pdf_sha256']
                or not c.get('image_paths') or c.get('content_type')!='image'
                or c['pdf_page_start']!=number or c['pdf_page_end']!=number):
            continue
        for block in c.get('source_blocks',[]):
            if block.get('pdf_page')!=number or block.get('type')!='image':
                continue
            rect=figure_rect(block.get('bbox'),*dimensions)
            if rect:
                choices.append(rect)
    if not choices:
        return None
    rect=max(choices,key=lambda r:r[2]*r[3])
    output=original.with_name('exercise_'+uuid.uuid4().hex+'.png')
    try:
        executable=shutil.which('pdftoppm')
        if not executable:
            return None
        cmd=[executable,'-f',str(number),'-l',str(number),'-scale-to',str(page['scale_to'])]
        for flag,value in zip(('-x','-y','-W','-H'),rect):
            cmd.extend([flag,str(value)])
        cmd.extend(['-singlefile','-png',str(src),str(output.with_suffix(''))])
        proc=subprocess.run(cmd,capture_output=True,timeout=remaining_timeout(deadline,30))
        if proc.returncode or not output.is_file() or sha256_file(src)!=page['source_pdf_sha256']:
            return None
        with output.open('rb') as fh:
            header=fh.read(24)
        if len(header)!=24 or struct.unpack('>II',header[16:24])!=rect[2:]:
            return None
        sha=sha256_file(output)
        path=original.with_name('figure_'+sha+'.png')
        if not path.exists():
            output.replace(path)
        checked_asset_bytes(path,sha)
        return dict(page,sha256=sha,bytes=path.stat().st_size,path=str(path),
                    source_page_hash=page['sha256'],region=list(rect))
    finally:
        output.unlink(missing_ok=True)


def rendered_page(pdf,page,cache,source_sha256,scale_to=2400,deadline=None):
    if not isinstance(page,int) or not 1<=page<=10000:
        raise ValueError('Invalid PDF page')
    pdf,cache=Path(pdf),Path(cache)
    if sha256_file(pdf)!=source_sha256:
        raise ValueError('Source PDF changed')
    folder=cache/source_sha256[:16]
    image=folder/f'pdf_{page:04d}.png';manifest=image.with_suffix('.json')
    if manifest.exists():
        meta=json.loads(manifest.read_text(encoding='utf-8'))
        if meta.get('source_pdf_sha256')!=source_sha256 or meta.get('pdf_page')!=page or meta.get('scale_to')!=scale_to:
            raise ValueError('Rendered-page cache identity differs')
        checked_asset_bytes(image,meta['sha256'])
        return image,meta
    if image.exists():
        raise ValueError('Rendered image lacks its provenance manifest')
    executable=shutil.which('pdftoppm')
    if not executable:
        raise RuntimeError('Poppler pdftoppm required for complete source-page reading')
    folder.mkdir(parents=True,exist_ok=True)
    result=subprocess.run([executable,'-f',str(page),'-l',str(page),'-scale-to',str(scale_to),'-singlefile','-png',str(pdf),str(image.with_suffix(''))],
                          capture_output=True,text=True,timeout=remaining_timeout(deadline,90))
    if result.returncode or not image.is_file():
        raise RuntimeError('PDF page rendering failed: '+result.stderr[:500])
    if sha256_file(pdf)!=source_sha256:
        raise ValueError('Source PDF changed during rendering; image is not certified')
    meta={'source_pdf_sha256':source_sha256,'pdf_page':page,'scale_to':scale_to,'sha256':sha256_file(image)}
    write_json(manifest,meta)
    return image,meta
