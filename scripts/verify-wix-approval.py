import json
import os
from pathlib import Path
import re
import subprocess
import sys

def validate_run(run, sha):
    if (run.get('name') != 'Wix preview' or run.get('conclusion') != 'success'
        or run.get('head_branch') != 'main' or run.get('head_sha') != sha
        or run.get('event') not in ('push', 'workflow_dispatch')
        or run.get('repository', {}).get('full_name') != 'angie26501-lgtm/yunplan'):
        raise ValueError('The approved commit has no matching successful preview run')

def validate_receipt(receipt, sha, site_id):
    if (receipt.get('sourceSha') != sha or receipt.get('mode') != 'preview'
        or receipt.get('siteId') != site_id
        or receipt.get('repository') != 'angie26501-lgtm/yunplan'
        or not receipt.get('verifiedFiles')):
        raise ValueError('No verified preview deployment receipt for this commit')

if __name__ == '__main__':
    sha = os.environ.get('APPROVED_SHA', '')
    if not re.fullmatch('[0-9a-f]{40}', sha):
        sys.exit('A complete reviewed SHA is required')
    if '--receipt' in sys.argv:
        config = json.loads(Path('wix-sync.json').read_text(encoding='utf-8'))
        receipt = json.loads(Path('.build/wix/preview-receipt.json').read_text(encoding='utf-8'))
        validate_receipt(receipt, sha, config['preview']['siteId'])
    else:
        run_id = os.environ.get('PREVIEW_RUN', '')
        if not run_id.isdecimal():
            sys.exit('Invalid run ID')
        run = json.loads(subprocess.check_output(['gh', 'api', f'repos/angie26501-lgtm/yunplan/actions/runs/{run_id}']))
        validate_run(run, sha)
