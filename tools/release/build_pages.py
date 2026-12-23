"""Build the public guide and results from reviewed offline files only."""
import argparse
import html
import posixpath
import re
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
REPO = 'https://github.com/AetheriusLumina/LocalMM-RAG'
BENCH = 'benchmarks/learner-v1/'
GUIDE = 'docs/usage/tour.html'
PAGES = {
    GUIDE: 'index.html',
    BENCH + 'run-123/index.html': 'results/index.html',
    'docs/architecture/index.html': 'workflow/index.html',
    BENCH + 'index.html': 'questions/index.html',
    BENCH + 'results-123.html': 'summary/index.html',
    BENCH + 'results-124.html': 'checks/index.html',
}
SLIDES = ('add', 'import', 'settings', 'chat', 'follow', 'scope', 'compare',
          'note', 'recall', 'temporary', 'compact', 'image', 'palette')
ASSETS = {f'docs/usage/{name}.png': name + '.png' for name in SLIDES}
ASSETS.update({'docs/architecture/' + name: 'workflow/' + name
               for name in ('runtime.svg', 'workflow.svg')})
NAV = [('index.html', '使用教程'), ('results/index.html', '实验结果'),
       ('workflow/index.html', '运行机制')]
NAV_STYLE = """<style>
.site-links{display:flex;align-items:center;gap:6px 18px;flex-wrap:wrap;margin:0 0 18px;
padding:0 0 12px;border-bottom:1px solid #97b3b65e;font:600 15px/1.6 system-ui,sans-serif}
.site-links a{color:#215964;text-decoration:none;background:transparent;border:0;
padding:5px 0;border-radius:0;white-space:nowrap}
.site-links a:hover,.site-links a:focus-visible{text-decoration:underline}
.site-links a[aria-current]{border-bottom:2px solid #0d766a;color:#076353}
.site-links a:last-child{margin-left:auto;font-size:14px}
@media(max-width:560px){.site-links{gap:5px 13px}.site-links a{font-size:14px}}
</style>"""


def render(source, destination, approved):
    """Keep local interactions intact and route source files to GitHub for reading."""
    content = (ROOT / source).read_text(encoding='utf-8')
    prefix = '../' if '/' in destination else './'

    def link(match):
        ref = urlsplit(match[1])
        if ref.scheme or ref.netloc or not ref.path:
            return match[0]
        target = posixpath.normpath(posixpath.join(posixpath.dirname(source), ref.path))
        if target not in approved:
            raise ValueError(f'Unlisted link in {source}: {target}')
        route = PAGES.get(target) or ASSETS.get(target)
        url = prefix + route if route else f'{REPO}/blob/main/{target}'
        return 'href="' + html.escape(url + ('#' + ref.fragment if ref.fragment else '')) + '"'

    content = re.sub(r'href="([^"]+)"', link, content)
    if source == GUIDE and tuple(re.findall(r'\["([\w-]+)","', content)) != SLIDES:
        raise ValueError('Review the tutorial images before publishing')
    links = []
    for path, label in NAV:
        state = ' aria-current="page"' if path == destination else ''
        links.append(f'<a href="{prefix}{path}"{state}>{label}</a>')
    links.append(f'<a href="{REPO}#readme">GitHub ↗</a>')
    menu = '<div role="navigation" aria-label="项目导览" class="site-links">' + ''.join(links) + '</div>'
    content = content.replace('</style>', '</style>' + NAV_STYLE, 1)
    return re.sub(r'<main\b[^>]*>', lambda m: m[0] + menu, content, count=1)


def build(output):
    """Write an empty destination. Never publish a whole checkout or a data directory."""
    approved = set((ROOT / 'tools/release/RELEASE_FILES.txt').read_text(encoding='utf-8').splitlines())
    output.mkdir(parents=True, exist_ok=False)
    for source, name in {**PAGES, **ASSETS}.items():
        file = ROOT / source
        if source not in approved or file.resolve() != file or not file.is_file():
            raise ValueError(f'Unreviewed source: {source}')
        target = output / name
        target.parent.mkdir(exist_ok=True)
        if source in PAGES:
            target.write_text(render(source, name, approved), encoding='utf-8')
        else:
            target.write_bytes(file.read_bytes())
    print(f'Created {len(PAGES)} pages with {len(ASSETS)} illustrations.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    build(parser.parse_args().output)
