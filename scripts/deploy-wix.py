"""Deploy a verified, tracked-file-only bundle. Credentials never enter artifacts or logs."""
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import urllib.error
import urllib.request
import uuid
import zipfile

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / 'wix-sync.json').read_text(encoding='utf-8'))

def account_headers(token):
    # These are account-level hosting APIs. Wix requires this context for API-key auth.
    return {'Authorization': token, 'wix-account-id': CONFIG['accountId']}

def verify(bundle, mode, sha):
    manifest = json.loads((bundle / 'manifest.json').read_text(encoding='utf-8'))
    if manifest['repository'] != 'angie26501-lgtm/yunplan' or manifest['sourceSha'] != sha:
        raise ValueError('Bundle does not match the approved repository and commit')
    entries = manifest['modes'][mode]
    paths = set()
    for entry in entries:
        rel = PurePosixPath(entry['path'])
        if rel.is_absolute() or '..' in rel.parts or str(rel) in paths:
            raise ValueError('Unsafe or duplicate artifact path')
        paths.add(str(rel))
        file = bundle / mode / str(rel)
        if file.is_symlink() or not file.resolve().is_relative_to((bundle / mode).resolve()):
            raise ValueError('Artifact leaves its directory')
        data = file.read_bytes()
        if len(data) != entry['bytes'] or hashlib.sha256(data).hexdigest() != entry['sha256']:
            raise ValueError('Artifact checksum mismatch')
        if mode == 'preview' and file.suffix == '.html' and b'noindex, nofollow, noarchive' not in data:
            raise ValueError('Preview noindex missing')
    actual = {p.relative_to(bundle / mode).as_posix() for p in (bundle / mode).rglob('*') if p.is_file()}
    if actual != paths or 'index.html' not in paths:
        raise ValueError('Artifact has missing or extra files')
    return entries

def snapshot_hashes(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        result = {}
        for info in archive.infolist():
            if info.is_dir() or info.filename == 'wix.config.json':
                continue
            if info.filename in result:
                raise ValueError('Duplicate remote file')
            result[info.filename] = hashlib.sha256(archive.read(info)).hexdigest()
        return result

def deploy(bundle, mode, sha):
    entries = verify(bundle, mode, sha)
    site = CONFIG[mode]['siteId']
    if not site or (mode == 'production' and site == CONFIG['preview']['siteId']):
        raise ValueError('A separate confirmed production site is required')
    key = os.environ.get('WIX_API_KEY', '')
    if not key:
        raise ValueError('WIX_API_KEY is missing; no Wix deployment was made')
    cli = ['npx', '--yes', '@wix/cli@' + CONFIG['cliVersion']]
    login = subprocess.run(cli + ['login', '--api-key', key], capture_output=True, timeout=120)
    if login.returncode:
        raise ValueError('Wix CI login failed; credential output suppressed')
    result = subprocess.run(cli + ['token'], capture_output=True, timeout=60)
    if result.returncode:
        raise ValueError('Wix token retrieval failed; output suppressed')
    token = result.stdout.decode().strip()
    if not token or '\n' in token:
        raise ValueError('Wix returned an unexpected token format')
    def request(url, method='GET', data=None, content_type=None, phase='request'):
        headers = account_headers(token)
        if content_type:
            headers['Content-Type'] = content_type
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=120) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            raise ValueError(f'Wix {phase}: HTTP {error.code}; response body suppressed') from None
    snapshot_url = f'https://www.wix.com/_api/wixstro-deployments/v1/instant-sites/{site}/download.zip'
    # Any failure stops the deploy. A failed read is never interpreted as an empty site.
    previous = snapshot_hashes(request(snapshot_url, phase='read current snapshot'))
    extras = sorted(set(previous) - {e['path'] for e in entries})
    if extras:
        raise ValueError('Remote-only files require separate deletion approval; deployment stopped')
    boundary = 'wix-sync-' + uuid.uuid4().hex
    body = bytearray()
    for entry in entries:
        filename = entry['path']
        if any(c in filename for c in '\r\n"'):
            raise ValueError('Unsafe multipart filename')
        body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="files"; filename="{filename}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode())
        body.extend((bundle / mode / filename).read_bytes())
        body.extend(b'\r\n')
    body.extend(f'--{boundary}--\r\n'.encode())
    url = f'https://www.wixapis.com/headless-business-setup/v1/headless-business/{site}/drop?campaign=mcp&agent=github/actions/unknown'
    response = json.loads(request(url, 'POST', bytes(body), 'multipart/form-data; boundary=' + boundary, phase='publish'))
    after = snapshot_hashes(request(snapshot_url, phase='verify published snapshot'))
    expected = {e['path']: e['sha256'] for e in entries}
    if after != expected:
        raise ValueError('Published content did not match the artifact; inspect before retrying')
    receipt = {'repository': 'angie26501-lgtm/yunplan', 'sourceSha': sha, 'mode': mode,
               'siteId': site, 'siteUrl': response.get('siteUrl'), 'verifiedFiles': len(entries)}
    (bundle / f'{mode}-receipt.json').write_text(json.dumps(receipt, indent=2), encoding='utf-8')
    print(json.dumps(receipt))

if __name__ == '__main__':
    try:
        mode, sha = sys.argv[1:3]
        if mode not in ('preview', 'production') or not re.fullmatch('[0-9a-f]{40}', sha):
            raise ValueError('Invalid mode or source SHA')
        deploy(Path(sys.argv[3]).resolve() if len(sys.argv) > 3 else ROOT / '.build/wix', mode, sha)
    except (ValueError, OSError, subprocess.SubprocessError, urllib.error.URLError) as error:
        # Do not echo API response bodies or subprocess output containing credentials.
        print(str(error) if isinstance(error, ValueError) else type(error).__name__, file=sys.stderr)
        sys.exit(1)
