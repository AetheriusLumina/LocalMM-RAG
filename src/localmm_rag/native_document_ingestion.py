"""Native original/AST/generated-view provenance, rechecked by the ready store."""
import base64
import hashlib
import io
import json
from pathlib import Path
import zipfile

from .native_document import native_atoms, normalize_native, validate_original_ast, _relative


def _sha(value):return hashlib.sha256(value).hexdigest()
def _json(path):return json.loads(path.read_text(encoding='utf-8-sig'))
def _write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('x',encoding='utf-8') as stream:json.dump(value,stream,ensure_ascii=False,indent=2)
def _inside(root,relative):
    target=(root/_relative(relative)).resolve()
    if not target.is_relative_to(root) or target==root:raise ValueError('Native artifact escaped attempt')
    return target
def _contained(root,path):
    path=Path(path).resolve()
    if not path.is_relative_to(root) or not path.is_file():raise ValueError('Missing/escaped native artifact')
    return path


def _source_image_hashes(original,kind):
    if kind!='docx':return set()
    with zipfile.ZipFile(io.BytesIO(original)) as archive:
        return {_sha(archive.read(name)) for name in archive.namelist() if name.startswith('word/media/') and not name.endswith('/')}


def _images(original,kind,ast,image_paths,asset_root):
    records=[record for record in native_atoms(ast) if record['kind']=='image']
    if set(image_paths)!={record['target'] for record in records}:raise ValueError('Native image mapping differs from AST')
    originals=_source_image_hashes(original,kind);bindings=[]
    original_by_name={}
    if kind=='docx':
        with zipfile.ZipFile(io.BytesIO(original)) as archive:
            original_by_name={Path(name).name:_sha(archive.read(name)) for name in archive.namelist() if name.startswith('word/media/') and not name.endswith('/')}
    for record in records:
        target=record['target'];relative=_relative(image_paths[target]);path=_inside(asset_root,relative)
        if path.suffix.lower() not in ('.png','.jpg','.jpeg') or not path.is_file():raise ValueError('Missing preserved native image')
        image=path.read_bytes();digest=_sha(image)
        if kind=='docx' and digest not in originals:raise ValueError('Native image does not come from uploaded DOCX')
        if kind=='docx' and not target.startswith('data:') and original_by_name.get(Path(target).name)!=digest:
            raise ValueError('Native image bytes differ from their original referenced member')
        if kind=='md':
            if not target.startswith('data:image/') or target not in original.decode('utf-8-sig'):
                raise ValueError('Markdown image is not an original embedded asset')
            if _sha(base64.b64decode(target.split(',',1)[1],validate=True))!=digest:
                raise ValueError('Preserved image differs from original Markdown image')
        bindings.append({'ast_pointer':record['ast_pointer'],'target_sha256':_sha(target.encode()),'path':relative,'sha256':digest})
    return bindings


def _navigation(navigation,ast_sha,pdf_sha,count):
    if (navigation.get('schema_version')!='localmm.native-view-navigation.v1'
            or navigation.get('source_ast_sha256')!=ast_sha or navigation.get('source_pdf_sha256')!=pdf_sha
            or type(navigation.get('page_count')) is not int or navigation['page_count']!=count
            or navigation.get('all_pages_candidates_only') is not True
            or navigation.get('formula_visual_verified') is not False
            or navigation.get('original_pagination_verified') is not False):
        raise ValueError('Native candidate navigation identity/status differs')
    mapping=navigation.get('page_candidates')
    if not isinstance(mapping,dict):raise ValueError('Native navigation mapping missing')
    return {key:value for key,value in mapping.items() if value}


def prepare_native(root,source,result,count,book_id,title,*,analysis_container='localmm-mineru-api'):
    """Normalize only verified original structures, retaining every checkpoint."""
    root=Path(root).resolve();source=Path(source).resolve();original=source.read_bytes();kind=source.suffix.lstrip('.').lower()
    ast_path=_contained(root,result['ast_path']);pdf_path=_contained(root,result['pdf_path']);nav_path=_contained(root,result['navigation_path'])
    if (result.get('source_kind')!=kind or result.get('source_sha256')!=_sha(original)
            or result.get('native_ast_sha256')!=_sha(ast_path.read_bytes())
            or result.get('source_pdf_sha256')!=_sha(pdf_path.read_bytes()) or result.get('candidate_only') is not True):
        raise ValueError('Native converter output is not bound to this original/AST/view')
    ast=_json(ast_path);check=validate_original_ast(original,kind,ast);navigation=_json(nav_path)
    source_audit=None
    if kind=='md':
        from .native_markdown_audit import collect_markdown_audit,validate_markdown_audit
        source_audit=collect_markdown_audit(original,root/'ingestion/original_markdown_audit',container=analysis_container)
        validate_markdown_audit(original,ast,source_audit)
        # This snapshot is produced from original bytes by a separate parser,
        # outside the converter result; ready registration compares it again.
        _write(root/'ingestion/original_markdown_audit.json',source_audit)
    candidates=_navigation(navigation,result['native_ast_sha256'],result['source_pdf_sha256'],count)
    if result.get('source_check',{}).get('extra_text')!=check['extra_text']:raise ValueError('Native header/footer source content differs')
    assets=Path(result['assets_root']).resolve()
    if not assets.is_relative_to(root) or not assets.is_dir():raise ValueError('Native asset root escaped attempt')
    bindings=_images(original,kind,ast,result['image_paths'],assets)
    for binding in bindings:
        image=navigation.get('images',{}).get(binding['sha256'])
        if image is None or not image.get('candidate_pages'):raise ValueError('Preserved source image absent from generated PDF navigation')
    markdown_path=root/'parsed/native.md';markdown_path.parent.mkdir(parents=True,exist_ok=True)
    # This is a derived inspection aid; original and full AST remain separate.
    text='\n\n'.join(record['text'] for record in native_atoms(ast))+'\n\n'+'\n\n'.join(e['text'] for e in check['extra_text'])
    with markdown_path.open('x',encoding='utf-8') as stream:stream.write(text)
    paths={'original_path':source.relative_to(root).as_posix(),'pdf_path':pdf_path.relative_to(root).as_posix(),
        'ast_path':ast_path.relative_to(root).as_posix(),'markdown_path':markdown_path.relative_to(root).as_posix()}
    document=normalize_native(ast,source_kind=kind,book_id=book_id,title=title,page_count=count,
        page_candidates=candidates,image_paths=result['image_paths'],extra_text=check['extra_text'],**paths)
    _write(root/'normalized/document.json',document)
    entries=[];referenced={binding['path'] for binding in bindings}
    for path in sorted(assets.rglob('*')):
        if not path.is_file():continue
        relative=path.relative_to(assets).as_posix()
        entries.append({'path':relative,'sha256':_sha(path.read_bytes()),'bytes':path.stat().st_size,
            'referenced':relative in referenced,'origin':'original_native_image'})
    _write(root/'parsed/assets_manifest.json',{'schema_version':'localmm-rag.assets.v1','assets_root':assets.relative_to(root).as_posix(),'assets':entries})
    # Converter layout can vary; its audit receipt is next to navigation.json.
    receipt=_contained(root,nav_path.parent/'RESULT.json');stopped=_contained(root,nav_path.parent/'container_stopped.json')
    stop=_json(stopped)
    if stop.get('exited') is not True or stop.get('network_mode')!='none' or stop.get('readonly_rootfs') is not True:
        raise ValueError('Native converter exit/isolation not confirmed')
    proof={'schema_version':'localmm.native-document-view.v1','source_kind':kind,'source_sha256':_sha(original),
        'source_pdf_sha256':result['source_pdf_sha256'],'native_ast_sha256':result['native_ast_sha256'],
        'native_navigation_sha256':_sha(nav_path.read_bytes()),'native_receipt_sha256':_sha(receipt.read_bytes()),
        'native_markdown_sha256':_sha(markdown_path.read_bytes()),
        'container_stop_sha256':_sha(stopped.read_bytes()),'rendered_pdf_pages':count,'candidate_only':True,
        'image_bindings':bindings,'normalization_paths':paths}
    _write(root/'ingestion/conversion.json',proof)
    files={'rendered_pdf':pdf_path,'native_ast':ast_path,'native_navigation':nav_path,'native_receipt':receipt,
        'native_container_stop':stopped,'native_markdown':markdown_path,'conversion_proof':root/'ingestion/conversion.json',
        'rendered_pdf_counter':root/'ingestion/pdf_count.json'}
    if source_audit is not None:
        files['native_source_audit']=root/'ingestion/original_markdown_audit.json'
        # conversion.json was already written exclusively; bind the separate
        # witness through declared artifact SHA and original hash at ready-time.
    return document,assets,files


def validate_native_ready(original,kind,document,data,manifest,attempt):
    """Independent ready-time recomputation, including actual native payload."""
    required={'rendered_pdf','native_ast','native_navigation','native_receipt','native_container_stop','native_markdown','conversion_proof','rendered_pdf_counter'}
    if not required<=set(data):raise ValueError('Native document proof incomplete')
    proof=json.loads(data['conversion_proof']);declarations=manifest['artifacts'];count=manifest['page_count']
    expected={'schema_version':'localmm.native-document-view.v1','source_kind':kind,'source_sha256':_sha(original),
        'source_pdf_sha256':declarations['rendered_pdf']['sha256'],'native_ast_sha256':declarations['native_ast']['sha256'],
        'native_navigation_sha256':declarations['native_navigation']['sha256'],'native_receipt_sha256':declarations['native_receipt']['sha256'],
        'native_markdown_sha256':declarations['native_markdown']['sha256'],
        'container_stop_sha256':declarations['native_container_stop']['sha256'],'rendered_pdf_pages':count,'candidate_only':True}
    if any(proof.get(key)!=value for key,value in expected.items()) or manifest.get('source_pdf_sha256')!=expected['source_pdf_sha256']:
        raise ValueError('Native original/AST/PDF proof identity differs')
    counter=json.loads(data['rendered_pdf_counter']);stop=json.loads(data['native_container_stop']);receipt=json.loads(data['native_receipt'])
    if (counter.get('source_sha256')!=expected['source_pdf_sha256'] or counter.get('page_count')!=count
            or stop.get('exited') is not True or stop.get('network_mode')!='none' or stop.get('readonly_rootfs') is not True):
        raise ValueError('Native view counter/exit/isolation differs')
    for key in ('source_kind','source_sha256','source_pdf_sha256','native_ast_sha256'):
        if receipt.get(key)!=expected[key]:raise ValueError('Native receipt belongs to another source')
    ast=json.loads(data['native_ast']);check=validate_original_ast(original,kind,ast)
    if kind=='md':
        from .native_markdown_audit import validate_markdown_audit
        if 'native_source_audit' not in data:raise ValueError('Independent original Markdown witness missing')
        validate_markdown_audit(original,ast,json.loads(data['native_source_audit']))
    navigation=json.loads(data['native_navigation']);candidates=_navigation(navigation,expected['native_ast_sha256'],expected['source_pdf_sha256'],count)
    records={record['ast_pointer']:record for record in native_atoms(ast) if record['kind']=='image'}
    bindings=proof.get('image_bindings',[])
    if {binding['ast_pointer'] for binding in bindings}!=set(records) or len(bindings)!=len(records):raise ValueError('Native image lineage incomplete/duplicated')
    image_paths={records[binding['ast_pointer']]['target']:binding['path'] for binding in bindings}
    assets=_inside(Path(attempt).resolve(),manifest['assets_root'])
    if _images(original,kind,ast,image_paths,assets)!=bindings:raise ValueError('Native image differs from original or proof')
    expected_paths={'original_path':declarations['source']['path'],'pdf_path':declarations['rendered_pdf']['path'],
        'ast_path':declarations['native_ast']['path'],'markdown_path':declarations['native_markdown']['path']}
    if proof.get('normalization_paths')!=expected_paths:raise ValueError('Native normalization paths differ')
    expected_document=normalize_native(ast,source_kind=kind,book_id=manifest['book_id'],title=manifest['title'],page_count=count,
        page_candidates=candidates,image_paths=image_paths,extra_text=check['extra_text'],**expected_paths)
    if document!=expected_document:raise ValueError('Normalized native content/candidates differ from actual original AST')
