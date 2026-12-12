import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { execFileSync } from 'node:child_process';

const root = process.cwd();
const output = path.resolve(process.argv[2] || '.build/wix');
if (output === root || !output.startsWith(root + path.sep)) throw Error('Output must be a new directory inside this checkout');
if (fs.existsSync(output)) throw Error('Output already exists; choose a fresh build directory');
const sha = execFileSync('git', ['rev-parse', 'HEAD'], { encoding: 'utf8' }).trim();
const tracked = execFileSync('git', ['ls-files', '-z'], { encoding: 'utf8' }).split('\0').filter(Boolean);
const folders = new Set(['50plus', 'assets', 'ilan-care', 'morning', 'observe', 'tools']);
const selected = tracked.filter(file => {
  const parts = file.split('/');
  return !parts.some(p => p.startsWith('.')) &&
    (parts.length === 1 || folders.has(parts[0])) &&
    /\.(?:html|css|js|svg|png|jpe?g|webp|gif|ico|woff2?)$/i.test(file) &&
    path.basename(file) !== '_template.html';
});
const selectedSet = new Set(selected);
if (!selectedSet.has('index.html')) throw Error('Missing index.html');
const manifest = { repository: 'angie26501-lgtm/yunplan', sourceSha: sha, modes: {} };
for (const mode of ['preview', 'production']) {
  const entries = [];
  for (const file of selected) {
    const absolute = path.join(root, file);
    if (fs.lstatSync(absolute).isSymbolicLink()) throw Error('Symlinks are not publishable');
    let bytes = fs.readFileSync(absolute);
    if (file.endsWith('.html')) {
      let html = bytes.toString('utf8');
      if (mode === 'preview') {
        html = html.replace(/<meta\b[^>]*name=["']robots["'][^>]*>/gi, '');
        html = html.replace(/<head\b[^>]*>/i, '$&\n<meta name="robots" content="noindex, nofollow, noarchive">');
        if (!html.includes('noindex, nofollow, noarchive')) throw Error(`Missing preview protection: ${file}`);
      }
      const localLink = value => {
        let url = value;
        if (/^https?:\/\/(?:www\.)?yunplan\.tw(?:\/|$)/i.test(url)) {
          const parsed = new URL(url);
          url = parsed.pathname + parsed.search + parsed.hash;
        } else if (/^(?:[a-z][\w+.-]*:|\/\/|#)/i.test(url)) return value;
        const at = url.search(/[?#]/);
        const base = at < 0 ? url : url.slice(0, at);
        const tail = at < 0 ? '' : url.slice(at);
        if (!base) return value;
        const target = base.startsWith('/') ? path.posix.normalize(base.slice(1)) : path.posix.normalize(path.posix.join(path.posix.dirname(file), base));
        if (target.startsWith('../')) throw Error(`Path leaves site: ${file}`);
        const normalized = target === '.' ? '' : target.replace(/\/$/, '');
        if (selectedSet.has(`${normalized ? normalized + '/' : ''}index.html`)) return `${base.endsWith('/') ? base : base + '/'}index.html${tail}`;
        return selectedSet.has(normalized) ? url : value;
      };
      // Rewrite navigation only; canonical URLs and external reference links retain their source values.
      html = html.replace(/(<a\b[^>]*\bhref=)(['"])([^'"]+)\2/gi, (all, before, quote, value) => before + quote + localLink(value) + quote);
      bytes = Buffer.from(html);
    }
    const dest = path.join(output, mode, file);
    fs.mkdirSync(path.dirname(dest), { recursive: true });
    fs.writeFileSync(dest, bytes);
    entries.push({ path: file, bytes: bytes.length, sha256: crypto.createHash('sha256').update(bytes).digest('hex') });
  }
  if (entries.length > 2000 || entries.reduce((n, e) => n + e.bytes, 0) > 20 * 1024 * 1024) throw Error('Wix static-site limit exceeded');
  manifest.modes[mode] = entries;
}
fs.writeFileSync(path.join(output, 'manifest.json'), JSON.stringify(manifest, null, 2));
console.log(JSON.stringify({ sourceSha: sha, filesPerMode: selected.length, output }));
