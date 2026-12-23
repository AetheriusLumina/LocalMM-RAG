"""Inspect dependency isolation without importing model frameworks or installing.

A venv still uses its base Python standard library and the system GPU driver.
This verifies third-party package provenance, not a standalone software bundle.
"""
import argparse
import importlib.metadata as metadata
import importlib.util
import json
from pathlib import Path
import re
import site
import sys

def _name(value):
    return re.sub(r'[-_.]+','-',value).lower()

def _inside(path,root):
    return Path(path).resolve().is_relative_to(root)

def validate_snapshot(snapshot,required_versions):
    """Return actionable failures; do not modify the supplied evidence."""
    errors=[]
    if not snapshot.get('prefix') or not snapshot.get('base_prefix'):
        return ['invalid_prefix']
    prefix=Path(snapshot['prefix']).resolve()
    base=Path(snapshot['base_prefix']).resolve()
    if prefix==base:errors.append('not_a_venv')
    major,minor=snapshot.get('python_major_minor',list(sys.version_info[:2]))
    # Exact standard-library roots are permitted; arbitrary .pth directories,
    # even without dist-info, are not. Do not allow every base-prefix child.
    stdlib={p.resolve() for p in (base,base/'Lib',base/'DLLs',base/f'python{major}{minor}.zip',
        base/'lib'/f'python{major}.{minor}',base/'lib'/f'python{major}.{minor}'/'lib-dynload',
        base/'lib'/f'python{major}{minor}.zip')}
    if snapshot.get('include_system_site_packages') is not False:
        errors.append('system_site_packages_enabled_or_unknown')
    if snapshot.get('user_site_enabled') is not False:errors.append('user_site_enabled_or_unknown')
    for entry in snapshot.get('sys_path',[]):
        if not _inside(entry,prefix) and Path(entry).resolve() not in stdlib:
            errors.append('external_sys_path:'+entry)
    distributions={_name(k):v for k,v in snapshot.get('distributions',{}).items()}
    for name,row in distributions.items():
        if not row.get('location') or not _inside(row['location'],prefix):errors.append('external_distribution:'+name)
    for name,version in required_versions.items():
        row=distributions.get(_name(name))
        if row is None:errors.append('missing:'+name)
        elif row.get('version')!=version:errors.append('version:'+name)
    for name,origins in snapshot.get('module_origins',{}).items():
        for origin in origins:
            if origin not in ('built-in','frozen') and not _inside(origin,prefix):errors.append('external_module:'+name)
    errors.extend(snapshot.get('module_errors',[]))
    return errors

def collect_snapshot():
    """Read installed metadata and import resolution; no torch/CUDA import."""
    cfg=Path(sys.prefix)/'pyvenv.cfg';include=None
    if cfg.is_file():
        for line in cfg.read_text(encoding='utf-8-sig').splitlines():
            key,sep,value=line.partition('=')
            if sep and key.strip()=='include-system-site-packages':include=value.strip().lower()=='true'
    distributions={_name(d.metadata['Name']):{'version':d.version,'location':str(d.locate_file(''))}
                   for d in metadata.distributions() if d.metadata.get('Name')}
    modules={};module_errors=[]
    for module in metadata.packages_distributions():
        try:
            spec=importlib.util.find_spec(module)
            if spec is None:
                module_errors.append('missing_module:'+module);continue
            origins=[spec.origin] if spec.origin else list(spec.submodule_search_locations or [])
            modules[module]=origins
        except (ImportError,ValueError,AttributeError) as error:
            module_errors.append('module_resolution:'+module+':'+type(error).__name__)
    return {'python':sys.version,'python_major_minor':list(sys.version_info[:2]),
            'executable':sys.executable,'prefix':sys.prefix,'base_prefix':sys.base_prefix,
            'include_system_site_packages':include,'user_site_enabled':site.ENABLE_USER_SITE,
            'sys_path':list(sys.path),'distributions':distributions,
            'module_origins':modules,'module_errors':module_errors}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--versions',type=Path,help='JSON object of exact required distribution versions')
    parser.add_argument('--output',type=Path,required=True,help='New JSON evidence file; never overwritten')
    args=parser.parse_args()
    expected=json.loads(args.versions.read_text(encoding='utf-8-sig')) if args.versions else {}
    snapshot=collect_snapshot();errors=validate_snapshot(snapshot,expected)
    result={'status':'fail' if errors else 'pass','errors':errors,'snapshot':snapshot,
            'scope':'third-party dependencies only; base Python, GPU driver and external services remain prerequisites'}
    with args.output.open('x',encoding='utf-8') as stream:json.dump(result,stream,ensure_ascii=False,indent=2)
    print(json.dumps({'status':result['status'],'errors':errors,'distributions':len(snapshot['distributions'])}))
    return 1 if errors else 0

if __name__=='__main__':raise SystemExit(main())
