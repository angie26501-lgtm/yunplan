import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

def module(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / file)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value

deploy = module('deploy_wix', 'deploy-wix.py')
approval = module('verify_approval', 'verify-wix-approval.py')

class SyncGates(unittest.TestCase):
    def test_cli_preview_targets_existing_preview_site_and_output_only(self):
        config = deploy.cli_project_config(ROOT / '.build/wix', 'preview', deploy.CONFIG['preview']['siteId'])
        self.assertEqual(config['appId'], deploy.CONFIG['preview']['appId'])
        self.assertEqual(config['siteId'], deploy.CONFIG['preview']['siteId'])
        self.assertEqual(config['site']['outputDirectory'], '../preview')

    def test_preview_verification_ignores_only_known_wix_hosting_tag(self):
        source = b'<html><head></head><body>Original</body></html>'
        hosted = b'<html><head></head><body>Original</body></html><script id="wix-site-script" src="hosting.js"></script>'
        self.assertTrue(deploy.preview_content_matches(hosted, source, 'index.html'))
        self.assertFalse(deploy.preview_content_matches(hosted.replace(b'Original', b'Changed'), source, 'index.html'))

    def test_api_key_requests_include_only_account_context(self):
        headers = deploy.account_headers('test-token')
        self.assertEqual(headers['wix-account-id'], deploy.CONFIG['accountId'])
        self.assertNotIn('wix-site-id', headers)
        self.assertEqual(headers['Authorization'], 'test-token')

    def test_both_modes_match_recorded_checksums(self):
        bundle = ROOT / '.build/wix'
        manifest = json.loads((bundle / 'manifest.json').read_text(encoding='utf-8'))
        for mode in ('preview', 'production'):
            self.assertGreater(len(deploy.verify(bundle, mode, manifest['sourceSha'])), 0)

    def test_unreviewed_sha_is_rejected(self):
        with self.assertRaises(ValueError):
            deploy.verify(ROOT / '.build/wix', 'production', '0' * 40)

    def test_tampered_page_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            bundle = Path(temp)
            (bundle / 'preview').mkdir()
            (bundle / 'preview/index.html').write_text('changed')
            manifest = {'repository': 'angie26501-lgtm/yunplan', 'sourceSha': 'a' * 40,
                        'modes': {'preview': [{'path': 'index.html', 'bytes': 7, 'sha256': 'invalid'}]}}
            (bundle / 'manifest.json').write_text(json.dumps(manifest))
            with self.assertRaises(ValueError):
                deploy.verify(bundle, 'preview', 'a' * 40)

    def test_build_success_without_wix_receipt_cannot_promote(self):
        with self.assertRaises(ValueError):
            approval.validate_receipt({}, 'a' * 40, deploy.CONFIG['preview']['siteId'])

    def test_different_preview_site_cannot_promote(self):
        receipt = {'sourceSha': 'a' * 40, 'mode': 'preview', 'siteId': 'wrong-site',
                   'repository': 'angie26501-lgtm/yunplan', 'verifiedFiles': 77}
        with self.assertRaises(ValueError):
            approval.validate_receipt(receipt, 'a' * 40, deploy.CONFIG['preview']['siteId'])

    def test_failed_or_pr_run_cannot_promote(self):
        run = {'name': 'Wix preview', 'conclusion': 'success', 'head_branch': 'main',
               'head_sha': 'a' * 40, 'event': 'pull_request',
               'repository': {'full_name': 'angie26501-lgtm/yunplan'}}
        with self.assertRaises(ValueError):
            approval.validate_run(run, 'a' * 40)

if __name__ == '__main__':
    unittest.main()
