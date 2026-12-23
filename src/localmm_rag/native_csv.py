"""Bounded native CSV verification and opt-in mature PDF-view rendering."""
import csv
import hashlib
from html.parser import HTMLParser
import io
import json
from pathlib import Path
import re
import subprocess

MAX_CSV_BYTES=2*1024*1024

class _Table(HTMLParser):
    """Accept cell text only; native CSV never needs links or external assets."""
    def __init__(self):
        super().__init__(convert_charrefs=True);self.rows=[];self.row=None;self.cell=None;self.tables=0
    def handle_starttag(self,tag,attrs):
        if attrs or tag not in ('table','tr','td','th','thead','tbody','tfoot','br'):raise ValueError('Unsupported CSV table markup')
        if tag=='table':self.tables+=1
        elif tag=='tr':
            if self.row is not None:raise ValueError('Nested CSV row')
            self.row=[]
        elif tag in ('td','th'):
            if self.row is None or self.cell is not None:raise ValueError('Invalid CSV cell')
            self.cell=[]
        elif tag=='br' and self.cell is not None:self.cell.append('\n')
    def handle_endtag(self,tag):
        if tag in ('td','th'):
            if self.cell is None:raise ValueError('Invalid CSV cell close')
            self.row.append(''.join(self.cell));self.cell=None
        elif tag=='tr':
            if self.row is None or self.cell is not None:raise ValueError('Invalid CSV row close')
            self.rows.append(self.row);self.row=None
    def handle_data(self,data):
        if self.cell is not None:self.cell.append(data)
        elif data.strip():raise ValueError('Unexpected text outside CSV cells')

def csv_rows(source):
    """Validate the bounded input before submitting any parser/render work."""
    if not isinstance(source,bytes) or not 0<len(source)<=MAX_CSV_BYTES:raise ValueError('CSV must be nonempty and at most 2 MiB')
    try:rows=list(csv.reader(io.StringIO(source.decode('utf-8-sig'),newline=''),strict=True))
    except (UnicodeError,csv.Error) as error:raise ValueError('CSV requires UTF-8 comma-delimited text') from error
    if (not rows or not rows[0] or len(rows)>1000 or len(rows[0])>64
        or any(len(row)!=len(rows[0]) for row in rows) or not any(cell for row in rows for cell in row)):
        raise ValueError('CSV requires a nonempty rectangular table within adapter limits')
    return rows

def validate_csv_cells(source,middle):
    """Reject unsupported/partial tables instead of silently losing cells."""
    rows=csv_rows(source)
    metadata=middle.get('metadata',{}) if isinstance(middle,dict) else {}
    document=metadata.get('document',{});pages=middle.get('pages',[]) if isinstance(middle,dict) else []
    if (metadata.get('file_suffix')!='csv' or document.get('page_count_kind')!='logical'
        or document.get('page_count')!=1 or len(pages)!=1 or pages[0].get('page_idx')!=0):raise ValueError('CSV needs exactly one verified logical page')
    blocks=pages[0].get('blocks',[])
    if len(blocks)!=1 or blocks[0].get('type')!='table':raise ValueError('CSV native payload must be one complete table')
    children=blocks[0].get('content',[])
    if not isinstance(children,list) or len(children)!=1 or children[0].get('type')!='table_body' or not isinstance(children[0].get('content'),str):raise ValueError('Unexpected CSV table payload')
    parser=_Table();parser.feed(children[0]['content']);parser.close()
    if parser.tables!=1 or parser.cell is not None or parser.row is not None or parser.rows!=rows:raise ValueError('Native CSV cells differ from original; do not accept partial table')
    payload=json.dumps(rows,ensure_ascii=False,separators=(',',':')).encode('utf-8')
    return {'row_count':len(rows),'cell_count':sum(map(len,rows)),'rows_sha256':hashlib.sha256(payload).hexdigest()}

def validate_normalized_csv(source,middle,document):
    """The store rechecks the actual indexed payload, not merely its producer."""
    validate_csv_cells(source,middle)
    pages=document.get('pages',[]);blocks=pages[0].get('blocks',[]) if len(pages)==1 else []
    expected_html=middle['pages'][0]['blocks'][0]['content'][0]['content']
    if (len(blocks)!=1 or blocks[0].get('type')!='table' or blocks[0].get('text')!=source.decode('utf-8-sig')
        or blocks[0].get('html')!=expected_html or blocks[0].get('captions')!=[]
        or blocks[0].get('pdf_page')!=1 or document.get('source',{}).get('normalization_input')!='native_middle_and_original_csv'):
        raise ValueError('Native normalized table differs from the verified original cells')

class DockerCsvRenderer:
    """Use installed DocVortex in the configured project container, never pip."""
    def __init__(self,container='localmm-mineru-api',docker='docker'):
        if not isinstance(container,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}',container):raise ValueError('Invalid native renderer container')
        self.container=container;self.docker=str(docker)
    def __call__(self,middle,audit):
        audit=Path(audit);audit.mkdir(parents=True,exist_ok=False)
        worker=Path(__file__).with_name('native_pdf_worker.py').read_text(encoding='utf-8')
        content=json.dumps(middle,ensure_ascii=False).encode('utf-8')
        if len(content)>8*1024*1024:raise ValueError('Native render input exceeds 8 MiB')
        command=[self.docker,'exec','-i',self.container,'/usr/bin/timeout','--kill-after=2','85','python3','-c',worker]
        identity={'worker_sha256':hashlib.sha256(worker.encode()).hexdigest(),'input_sha256':hashlib.sha256(content).hexdigest(),
            'container':self.container,'container_timeout_seconds':85,'host_timeout_seconds':95,'new_dependencies':False}
        with (audit/'request.json').open('x',encoding='utf-8') as stream:json.dump(identity,stream,indent=2)
        try:result=subprocess.run(command,input=content,capture_output=True,timeout=95)
        except (OSError,subprocess.TimeoutExpired) as error:
            # A host-side timeout does not establish the container's exit.
            # Preserve partial output exactly, and record that uncertainty.
            stdout=getattr(error,'output',None);stderr=getattr(error,'stderr',None)
            if stdout is not None:(audit/'partial_stdout.bin').write_bytes(stdout.encode() if isinstance(stdout,str) else stdout)
            if stderr is not None:(audit/'partial_stderr.log').write_bytes(stderr.encode() if isinstance(stderr,str) else stderr)
            with (audit/'failure.json').open('x',encoding='utf-8') as stream:json.dump({'type':type(error).__name__,'message':str(error),
                'partial_stdout_available':stdout is not None,'partial_stderr_available':stderr is not None,'group_exit_confirmed':False},stream)
            raise ValueError('Native renderer unavailable or timed out; no ready registration') from error
        (audit/'stdout.bin').write_bytes(result.stdout);(audit/'stderr.log').write_bytes(result.stderr)
        with (audit/'exit.json').open('x',encoding='utf-8') as stream:json.dump({'returncode':result.returncode,'bytes':len(result.stdout)},stream)
        if result.returncode or not result.stdout.startswith(b'%PDF-') or len(result.stdout)>64*1024*1024:raise ValueError('Native renderer did not return a bounded PDF')
        return result.stdout
