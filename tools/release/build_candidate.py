"""Export only the reviewed LocalMM-RAG files and record their SHA256."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re

ROOT = Path(__file__).resolve().parents[2]
LIST = Path(__file__).with_name('RELEASE_FILES.txt')
TEXT_TYPES = {'.py', '.md', '.txt', '.json', '.lock', '.yaml', '.yml', '.ts', '.tsx', '.css',
              '.ps1', '.template', '.overlay', '.html'}
# Only reviewed, pinned fixtures, application artwork demonstration screenshots and the standalone browser check are pinned.
BINARY_FIXTURES = {
    'docs/usage/guide-window.png':
        '9e80b8d6b535e29340e517b6d1c8b5f9ed18af471b889bd2f11fc59cc204c920',
    'benchmarks/learner-v1/run-123/preview.png':
        'bf3f8ebd64a5ce2722c5a93a162ec4039d4fae47082e1753060a2b01ad55dca2',
    'benchmarks/learner-v1/run-123/verification.png':
        '21e4f4541a8a7031af75edc331d21c53502d2b450cdc5736499726a2f1db3707',
    'benchmarks/release/desktop-acceptance/desktop.png':
        '26350b45a529f1bc48b99d9a4e7adf2ffa763d4ec5c6d92e4b4461ff18ce5bb9',
    'benchmarks/release/desktop-acceptance/mobile-palette.png':
        '06c8aa75963d77a8792d5169a792c47e91bf2e21766c6c63ddc28a94b0c55f13',
    'deploy/windows/launcher/LocalMM-RAG.ico':
        '5e9356ecbf5326de21ea50fc808676d6c666d9534dfd9636cc1e2fa084697946',
    'deploy/windows/launcher/icon-preview.png':
        'af84b83223448e538e24984dbaeaa468c36ebc29e408046ff3b74ea60f9c5d90',
    'docs/architecture/overview.png':
        'c2d74344d43be7cbd90a5f0d345f5233870ce7563a4a39a3b6dab3e021b94b22',
    'docs/architecture/runtime.svg':
        '00aa598b57f941b5cf846f7f2d2c31dc8542beb5e4f926c7fd10bdf1fbc0b8f7',
    'docs/architecture/workflow.svg':
        '3a179eff949f92d46b21ff891161909d5403d6bc2b5a46bf500a62bd0332cc35',
    'docs/usage/add.png':
        '285bee8ab70281eab27abe97ccd44cda22188220067f20510edfc3a57f08a87b',
    'docs/usage/chat.png':
        '3bdb8c2c5e751965057e4a327ff00288bd90f98c1f0bc9e29b3efaae1a615c9d',
    'docs/usage/compact.png':
        '15bb795d1656ced704ec1d41da54375f510357a04e741e41f5029684597986f8',
    'docs/usage/compare.png':
        '884918f92bfa592ac6291f0eceb1e4cabf849e889baff8c1bad373645ba2f340',
    'docs/usage/follow.png':
        '292436530d4246b7b2a9468b5f4b73888a30df95da1dcaafbe66b0d143198f51',
    'docs/usage/image.png':
        '5ce4c98d9b8b6ddf4cc9d4b8ebdc993aed803c78a9f6eec9c4a98ef6a2de99d2',
    'docs/usage/import.png':
        '83dc242e8fce50b7cb966fac220e3665ab9b25905a472d0e446025a08c5aef9d',
    'docs/usage/note.png':
        '6c18e8a3ab0da87d5ada40f2be3c5aa5e6d42e031cdc6ba3d75b1e3ce046a02e',
    'docs/usage/palette.png':
        '54ec95ecf1b4a8a9a7085c43b1f9c1a47d70b3bce8fd65455951e54215833d27',
    'docs/usage/recall.png':
        '51d3cc2d146ad754e760cd549005b019483fa8d377e04d99653b1fe2e6b07d3a',
    'docs/usage/scope.png':
        'd8911680686c311036c50e712bc1864e1d423163a285c1e6e935994fdbe984a0',
    'docs/usage/settings.png':
        'ba599d02237e0e6b2c715887a79b105294a72cc299e190fab1643971d778856e',
    'docs/usage/temporary.png':
        'ce77d9c7488d3892cf79335736d316ab65d9d39c61b9bf656e847303ace62cca',
    'examples/weather-station/observation.png':
        '0d95376d2804ec6504973aa762e54e1dec999595d56b4d6c1ec511085a8994c6',
    'tools/browser/check.cjs':
        'ece3fdb6e12359002f041d561e25b31de80610aff76b329bf6320c20633c3950',
}
SECRET = re.compile(
    r'sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{25,}|github_pat_[A-Za-z0-9_]{25,}'
    r'|-----BEGIN [A-Z ]*PRIVATE KEY-----|eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}'
)


def release_entries(root, list_path):
    """Validate the complete input set before creating the output directory."""
    seen = set()
    for line in list_path.read_text(encoding='utf-8').splitlines():
        if not line or line.startswith('#'):
            continue
        relative = PurePosixPath(line)
        if (relative.is_absolute() or relative.as_posix() != line or '..' in relative.parts
                or '\\' in line or ':' in line or line.casefold() in seen):
            raise ValueError(f'Invalid or repeated release path: {line}')
        seen.add(line.casefold())
        if (line not in BINARY_FIXTURES and relative.suffix not in TEXT_TYPES
                and relative.name not in {'.gitattributes', '.gitignore', 'LICENSE', 'UPSTREAM_LICENSE', 'Dockerfile'}):
            raise ValueError(f'Unapproved file type: {line}')
        source = root.joinpath(*relative.parts)
        if source.resolve() != source or not source.is_file():
            raise ValueError(f'Release file is missing or resolves elsewhere: {line}')
        payload = source.read_bytes()
        if line in BINARY_FIXTURES:
            if hashlib.sha256(payload).hexdigest() != BINARY_FIXTURES[line]:
                raise ValueError(f'Pinned file differs from reviewed copy: {line}')
        elif SECRET.search(payload.decode('utf-8-sig')):
            raise ValueError(f'Potential credential in release file: {line}')
        yield relative, payload


def build(output):
    target = output.resolve()
    if target.is_relative_to(ROOT) and not target.is_relative_to(ROOT / '.local/release'):
        raise ValueError('Place the candidate outside the repository or under .local/release')
    entries = list(release_entries(ROOT, LIST))
    if not entries:
        raise ValueError('Empty release list')
    target.mkdir(parents=True, exist_ok=False)
    manifest = []
    for relative, payload in entries:
        destination = target.joinpath(*relative.parts)
        destination.parent.mkdir(parents=True, exist_ok=True)
        # Export the validated bytes, even if an editor subsequently replaces
        # the source file while the candidate is being assembled.
        with destination.open('xb') as stream:
            stream.write(payload)
        manifest.append({'path': relative.as_posix(), 'bytes': len(payload),
                         'sha256': hashlib.sha256(payload).hexdigest()})
    (target / 'RELEASE_MANIFEST.json').write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    return len(manifest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--output', type=Path)
    mode.add_argument('--verify', type=Path,
                      help='Compare every file in an export with the source allowlist and SHA256 manifest')
    args = parser.parse_args()
    if args.verify is not None:
        count = verify(args.verify)
        print(f'Verified {count} files and their manifest.')
        return
    count = build(args.output)
    print(f'Wrote {count} reviewed files to {args.output.resolve()}')


def verify(output):
    target = output.resolve(strict=True)
    expected = {rel.as_posix(): data for rel, data in release_entries(ROOT, LIST)}
    manifest_name = 'RELEASE_MANIFEST.json'
    actual = set()
    for entry in target.rglob('*'):
        if entry.resolve() != entry:
            raise ValueError(f'Unexpected link in export: {entry.relative_to(target)}')
        if entry.is_file():
            actual.add(entry.relative_to(target).as_posix())
    if actual != set(expected) | {manifest_name}:
        raise ValueError('Export is missing files or contains additional files.')
    rows = []
    for name, data in expected.items():
        if (target / name).read_bytes() != data:
            raise ValueError(f'Export differs from source: {name}')
        rows.append({'path': name, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()})
    if json.loads((target / manifest_name).read_text(encoding='utf-8')) != rows:
        raise ValueError('Manifest differs from the reviewed source.')
    return len(rows)


if __name__ == '__main__':
    main()
