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
from urllib.parse import quote, urljoin, urlsplit, urlunsplit
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor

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

def cli_project_config(bundle, mode, site):
    return {'projectType': 'Site', 'appId': CONFIG[mode]['appId'], 'siteId': site,
            'site': {'outputDirectory': '../' + mode}}

def preview_content_matches(actual, expected, filename):
    if filename.endswith('.html'):
        # Wix documents this generated hosting tag; it is not part of the user's source.
        pattern = r'<script\b[^>]*\bid=["\']wix-site-script["\'][^>]*>[\s\S]*?</script>'
        actual = re.sub(pattern, '', actual.decode('utf-8'), flags=re.I).strip()
        return actual == expected.decode('utf-8').strip()
    return actual == expected

def create_cli_preview(bundle, sha, entries, cli, site):
    project = bundle / 'cli-project'
    project.mkdir(exist_ok=True)
    (project / 'wix.config.json').write_text(json.dumps(cli_project_config(bundle, 'preview', site)), encoding='utf-8')
    (project / 'package.json').write_text(json.dumps({'name': 'yunplan-preview-deploy', 'version': '1.0.0', 'private': True}), encoding='utf-8')
    result = subprocess.run(cli + ['preview'], cwd=project, capture_output=True, timeout=300)
    if result.returncode:
        diagnostic = (result.stdout + result.stderr).decode(errors='replace')
        diagnostic = diagnostic.replace(os.environ.get('WIX_API_KEY', 'missing-key'), '[REDACTED]')
        diagnostic = re.sub(r'\x1b\[[0-9;]*[A-Za-z]', '', diagnostic)
        diagnostic = re.sub(r'https?://\S+|[A-Za-z0-9_./+~=-]{60,}', '[REDACTED]', diagnostic)
        raise ValueError('Wix CLI preview failed: ' + diagnostic[-2500:])
    output = re.sub(r'\x1b\[[0-9;]*[A-Za-z]', '', result.stdout.decode(errors='replace'))
    candidates = re.findall(r'https://[^\s"\'<>`]+', output)
    urls = list(dict.fromkeys(url.rstrip('.,;)') for url in candidates
                             if urlsplit(url.rstrip('.,;)')).hostname
                             and urlsplit(url.rstrip('.,;)')).hostname.endswith('.wix-site-host.com')
                             and url.rstrip('.,;)').rstrip('/') != CONFIG['preview']['url'].rstrip('/')))
    if len(urls) != 1:
        hosts = sorted({urlsplit(url).hostname or '' for url in candidates})
        raise ValueError('CLI preview URL not uniquely identified; returned hostnames: ' + ', '.join(hosts))
    url = urls[0]
    def verify_entry(entry):
        target = urljoin(url.rstrip('/') + '/', quote(entry['path'], safe='/'))
        parsed, original = urlsplit(target), urlsplit(url)
        target = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, original.query, ''))
        with urllib.request.urlopen(target, timeout=45) as response:
            data = response.read()
        if not preview_content_matches(data, (bundle / 'preview' / entry['path']).read_bytes(), entry['path']):
            raise ValueError('Preview content mismatch: ' + entry['path'])
        return entry['path']
    with ThreadPoolExecutor(max_workers=6) as pool:
        verified = list(pool.map(verify_entry, entries))
    receipt = {'repository': 'angie26501-lgtm/yunplan', 'sourceSha': sha, 'mode': 'preview',
               'siteId': site, 'siteUrl': url, 'verifiedFiles': len(verified), 'published': False}
    (bundle / 'preview-receipt.json').write_text(json.dumps(receipt, indent=2), encoding='utf-8')
    if os.environ.get('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as output_file:
            output_file.write('url=' + url + '\n')
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as summary:
            summary.write(f'## Wix 預覽已建立\n\n[檢查此版本]({url})\n\nGitHub 版本：`{sha}`\n\n已驗證 {len(verified)} 個檔案。這是獨立預覽，尚未正式發布。\n')
    print(json.dumps(receipt))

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
    if mode == 'preview':
        create_cli_preview(bundle, sha, entries, cli, site)
        return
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
