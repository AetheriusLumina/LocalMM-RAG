"""Explicit fixed components, per-file offline container, complete failure audit."""
from __future__ import annotations

import base64
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
from xml.etree import ElementTree as ET
import uuid
import zipfile

from .native_document import preflight_native, native_atoms, validate_original_ast

DEFAULT_IMAGE='gotenberg/gotenberg@sha256:4c0eb92ef22e5d5fb0a49eac924b63d85d0b0334ea3365a1f5ca428f367b3054'
PANDOC_SHA256='8d24593ab72a499f0b6b6a7e1eea7ba930eba715e17a0c1642393c44d3fa23d5'


def _sha(value):return hashlib.sha256(value).hexdigest()
def _write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('x',encoding='utf-8') as stream:json.dump(value,stream,ensure_ascii=False,indent=2)


def canonical_docx(source):
    """Normalize only OPC wrapper serialization in a derived package."""
    def tree(node):return (node.tag,sorted(node.attrib.items()),node.text,node.tail,[tree(child) for child in node])
    wrappers={'[Content_Types].xml':'http://schemas.openxmlformats.org/package/2006/content-types',
              'word/_rels/document.xml.rels':'http://schemas.openxmlformats.org/package/2006/relationships'}
    target=io.BytesIO();changed=[]
    with zipfile.ZipFile(io.BytesIO(source)) as original,zipfile.ZipFile(target,'w') as output:
        for member in original.infolist():
            data=original.read(member.filename)
            if member.filename in wrappers:
                before=ET.fromstring(data);ET.register_namespace('',wrappers[member.filename])
                normalized=ET.tostring(before,encoding='utf-8',xml_declaration=True)
                if tree(ET.fromstring(normalized))!=tree(before):raise ValueError('OPC serialization changed expanded XML')
                if normalized!=data:changed.append(member.filename)
                data=normalized
            output.writestr(member,data)
    result=target.getvalue()
    with zipfile.ZipFile(io.BytesIO(source)) as a,zipfile.ZipFile(io.BytesIO(result)) as b:
        other_equal=all(a.read(name)==b.read(name) for name in a.namelist() if name not in wrappers)
    if not other_equal:raise ValueError('OPC control changed original content parts')
    return result,{'source_sha256':_sha(source),'normalized_sha256':_sha(result),
        'changed_parts':changed,'expanded_xml_equal':True,'other_parts_byte_equal':True}


class DockerDocumentConverter:
    def __init__(self,*,pandoc_root,pandoc_sha256=PANDOC_SHA256,image=DEFAULT_IMAGE,
                 analysis_container='localmm-mineru-api',docker='docker'):
        self.pandoc_root=Path(pandoc_root).resolve();self.pandoc_sha256=pandoc_sha256
        if not re.fullmatch(r'[a-f0-9]{64}',pandoc_sha256 or ''):raise ValueError('Pandoc SHA required')
        if not re.fullmatch(r'gotenberg/gotenberg@sha256:[a-f0-9]{64}',image or ''):raise ValueError('Fixed image digest required')
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}',analysis_container or ''):raise ValueError('Invalid analysis container')
        self.image=image;self.analysis_container=analysis_container;self.docker=str(docker)

    def _run(self,command,audit,label,*,timeout=100,input=None):
        _write(audit/(label+'.request.json'),{'command':command,'timeout_seconds':timeout,
            'input_sha256':_sha(input) if input is not None else None,'input_bytes':len(input) if input is not None else 0})
        try:result=subprocess.run(command,input=input,capture_output=True,timeout=timeout)
        except (OSError,subprocess.TimeoutExpired) as error:
            for attr,suffix in (('output','partial_stdout.bin'),('stderr','partial_stderr.log')):
                value=getattr(error,attr,None)
                if value is not None:(audit/(label+'.'+suffix)).write_bytes(value if isinstance(value,bytes) else value.encode())
            _write(audit/(label+'.failure.json'),{'type':type(error).__name__,'message':str(error),'exit_confirmed':False})
            raise ValueError('Document conversion command unavailable/timed out; original and partial output retained') from error
        (audit/(label+'.stdout.bin')).write_bytes(result.stdout);(audit/(label+'.stderr.log')).write_bytes(result.stderr)
        _write(audit/(label+'.exit.json'),{'returncode':result.returncode,'exit_confirmed':True})
        if result.returncode:raise ValueError('Document conversion command failed; original and output retained')
        return result.stdout

    def __call__(self,source,audit):
        source=Path(source).resolve();audit=Path(audit).resolve()
        original=source.read_bytes();kind=source.suffix.lower().lstrip('.')
        check=preflight_native(original,kind)
        binary=self.pandoc_root/'bin/pandoc'
        if not binary.is_file() or _sha(binary.read_bytes())!=self.pandoc_sha256:raise ValueError('Configured Pandoc bytes changed')
        audit.mkdir(parents=True,exist_ok=False)
        for name in ('input','output','tmp','commands'):(audit/name).mkdir()
        commands=audit/'commands';output=audit/'output'
        prepared=original
        if kind=='docx':
            prepared,proof=canonical_docx(original);_write(audit/'opc_control.json',proof)
        (audit/'input'/('source.'+kind)).write_bytes(prepared)
        _write(audit/'source_preflight.json',check)
        container='localmm-doc-'+uuid.uuid4().hex[:16];start_attempted=False;stop_error=None
        command=[self.docker,'run','--detach','--name',container,'--network','none','--read-only',
            '--cpus','2','--memory','2g','--pids-limit','256','--cap-drop','ALL','--security-opt','no-new-privileges','--init',
            '--mount','type=bind,src='+str(audit/'input')+',dst=/input,readonly',
            '--mount','type=bind,src='+str(self.pandoc_root)+',dst=/tools,readonly',
            '--mount','type=bind,src='+str(output)+',dst=/output',
            '--mount','type=bind,src='+str(audit/'tmp')+',dst=/tmp',
            '--entrypoint','/bin/sleep',self.image,'infinity']
        try:
            start_attempted=True
            self._run(command,commands,'start')
            prefix=[self.docker,'exec',container,'/usr/bin/timeout','--kill-after=5','90']
            self._run(prefix+['/tools/bin/pandoc','--version'],commands,'pandoc_version')
            self._run(prefix+['/usr/bin/libreoffice','--version'],commands,'libreoffice_version')
            options=['/tools/bin/pandoc','--sandbox','--fail-if-warnings']
            read_options=(['--from=docx','--extract-media=/output/media'] if kind=='docx'
                else ['--from=markdown-smart+tex_math_dollars+footnotes+pipe_tables'])
            self._run(prefix+options+read_options+['--to=json','/input/source.'+kind,'--output=/output/ast.json'],commands,'native_ast')
            ast_bytes=(output/'ast.json').read_bytes()
            if len(ast_bytes)>48*1024*1024:raise ValueError('Native AST exceeds adapter budget')
            ast=json.loads(ast_bytes);check=validate_original_ast(original,kind,ast);records=native_atoms(ast)
            assets={};image_paths={};image_aliases={}
            (output/'assets/images').mkdir(parents=True)
            for record in records:
                if record['kind']!='image':continue
                target=record['target']
                if target.startswith('data:image/'):
                    match=re.fullmatch(r'data:image/(png|jpeg|jpg);base64,([A-Za-z0-9+/=\r\n]+)',target)
                    if not match:raise ValueError('Unsupported embedded image; convert to PDF')
                    data=base64.b64decode(match.group(2),validate=True)
                elif kind=='docx' and target.startswith('/output/media/'):
                    asset=(output/target.removeprefix('/output/')).resolve()
                    if not asset.is_relative_to((output/'media').resolve()) or not asset.is_file() or asset.is_symlink():
                        raise ValueError('Native image escaped its extracted media root')
                    data=asset.read_bytes()
                else:
                    raise ValueError('Image is missing or external; embed it, supply a complete file, or convert to PDF')
                if not 0<len(data)<=16*1024*1024:raise ValueError('Native image exceeds budget')
                suffix='.png' if data.startswith(b'\x89PNG\r\n\x1a\n') else '.jpg' if data.startswith(b'\xff\xd8') else None
                if suffix is None:raise ValueError('This image type cannot yet be preserved; convert to PDF')
                # Keep Windows attempt paths short; the complete SHA remains
                # the identity and a filename collision always fails closed.
                alias=_sha(data);relative='images/native_'+alias[:16]+suffix;path=output/'assets'/relative
                if not path.exists():path.write_bytes(data)
                elif path.read_bytes()!=data:raise ValueError('Native asset identity collision')
                assets[alias]=data;image_paths[target]=relative;image_aliases[record['ast_pointer']]=alias
            conversion_input='/input/source.docx'
            if kind=='md':
                self._run(prefix+options+['--from=json','--to=docx','/output/ast.json','--output=/output/native.docx'],commands,'markdown_docx')
                conversion_input='/output/native.docx'
            pdf_filter='pdf:writer_pdf_Export:'+json.dumps({'UseLosslessCompression':{'type':'boolean','value':'true'},
                'ReduceImageResolution':{'type':'boolean','value':'false'}},separators=(',',':'))
            (output/'pdf').mkdir()
            self._run(prefix+['/usr/bin/libreoffice','-env:UserInstallation=file:///tmp/profile','--headless','--nologo','--nodefault',
                '--nofirststartwizard','--convert-to',pdf_filter,'--outdir','/output/pdf',conversion_input],commands,'pdf_view')
            pdfs=list((output/'pdf').glob('*.pdf'))
            if len(pdfs)!=1:raise ValueError('Conversion did not produce one complete PDF view')
            pdf=pdfs[0].read_bytes()
            if not pdf.startswith(b'%PDF-') or len(pdf)>64*1024*1024:raise ValueError('Generated PDF is invalid or too large')
            nav_records=[]
            for record in records:
                item={k:record[k] for k in ('kind','ast_pointer','text')}
                if 'segments' in record:item['segments']=record['segments']
                if record['kind']=='image':item['asset_alias']=image_aliases[record['ast_pointer']]
                nav_records.append(item)
            nav_records.extend({'kind':'text','ast_pointer':'opc:'+e['part'],'text':e['text']} for e in check['extra_text'])
            packet={'pdf_base64':base64.b64encode(pdf).decode(),'source_pdf_sha256':_sha(pdf),'source_ast_sha256':_sha(ast_bytes),
                'records':nav_records,'assets':{key:base64.b64encode(value).decode() for key,value in assets.items()}}
            raw=json.dumps(packet,ensure_ascii=True).encode();(audit/'navigation_request.json').write_bytes(raw)
            worker=Path(__file__).with_name('native_document_worker.py').read_text(encoding='utf-8')
            response=self._run([self.docker,'exec','-i',self.analysis_container,'/usr/bin/timeout','--kill-after=2','85',
                'python3','-c',worker],commands,'navigation',timeout=95,input=raw)
            navigation=json.loads(response)
            if (navigation.get('schema_version')!='localmm.native-view-navigation.v1'
                    or navigation['source_pdf_sha256']!=_sha(pdf) or navigation['source_ast_sha256']!=_sha(ast_bytes)):
                raise ValueError('Native navigation identity differs')
            if any(not item['candidate_pages'] for item in navigation['images'].values()):
                raise ValueError('An original image could not be confirmed in the PDF view; no partial ready')
            _write(audit/'navigation.json',navigation)
            result={'source_kind':kind,'source_sha256':_sha(original),'source_pdf_sha256':_sha(pdf),'native_ast_sha256':_sha(ast_bytes),
                'ast_path':str(output/'ast.json'),'pdf_path':str(pdfs[0]),'assets_root':str(output/'assets'),
                'image_paths':image_paths,'navigation_path':str(audit/'navigation.json'),'source_check':check,
                'worker_sha256':_sha(worker.encode()),'container':container,'candidate_only':True}
            if source.read_bytes()!=original:raise ValueError('Original changed during conversion')
        except Exception as error:
            _write(audit/'failure.json',{'type':type(error).__name__,'message':str(error),'source_sha256':_sha(original)})
            raise
        finally:
            # The CLI can time out after Docker created the container but before
            # returning its ID. The owned unique name must still be stopped.
            if start_attempted:
                try:
                    self._run([self.docker,'stop','--time','2',container],commands,'stop',timeout=20)
                    state=json.loads(self._run([self.docker,'inspect',container],commands,'inspect_stopped',timeout=20))[0]
                    if state['State']['Status']!='exited':raise ValueError('Converter exit not confirmed')
                    _write(audit/'container_stopped.json',{'container':container,'exited':True,'image_id':state['Image'],
                        'network_mode':state['HostConfig']['NetworkMode'],'readonly_rootfs':state['HostConfig']['ReadonlyRootfs']})
                except Exception as error:stop_error=error
            if stop_error is not None:raise ValueError('Converter stop/exit was not confirmed; no ready registration') from stop_error
        _write(audit/'RESULT.json',result)
        return result
