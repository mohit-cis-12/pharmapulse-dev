// Phase 5 suite runner — executes every *-test.mjs (plus named walkthroughs)
// sequentially with a hard per-test timeout, recording pass/fail/timeout to
// tests/shots/run-all-results.json and a human log. Never stops on failure.
import { spawnSync } from 'child_process';
import fs from 'fs';
import path from 'path';

const DIR = path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1'));
const OUT = path.join(DIR, 'shots');
fs.mkdirSync(OUT, { recursive: true });

// 7 min cap — most tests finish in <60s, but the full director walkthrough and
// a few LLM-heavy diagnostics legitimately run 2-3 min.
const TIMEOUT_MS = Number(process.env.TEST_TIMEOUT_MS || 420000);
const env = {
  ...process.env,
  BASE: process.env.BASE || 'http://localhost:8001',
  EMAIL: process.env.EMAIL || 'dikshant.b@ciscientists.com',
  PASS: process.env.PASS || 'bhatia@770B2',
};

const skip = new Set(['run-all.mjs']);
const only = process.argv[2] ? new RegExp(process.argv[2], 'i') : null;
const files = fs.readdirSync(DIR)
  .filter((f) => f.endsWith('.mjs') && !skip.has(f))
  .filter((f) => !only || only.test(f))
  .sort();

const results = [];
let pass = 0, fail = 0, timeout = 0;
for (const f of files) {
  const started = Date.now();
  process.stdout.write(`[${results.length + 1}/${files.length}] ${f} ... `);
  const r = spawnSync('node', [path.join(DIR, f)], { env, timeout: TIMEOUT_MS, encoding: 'utf8' });
  const ms = Date.now() - started;
  let status;
  if (r.error && r.error.code === 'ETIMEDOUT') { status = 'timeout'; timeout++; }
  else if (r.status === 0) { status = 'pass'; pass++; }
  else { status = 'fail'; fail++; }
  console.log(`${status.toUpperCase()} (${(ms / 1000).toFixed(0)}s)`);
  const tail = ((r.stdout || '') + (r.stderr || '')).split('\n').filter(Boolean).slice(-12).join('\n');
  results.push({ file: f, status, ms, tail });
  fs.writeFileSync(path.join(OUT, 'run-all-results.json'), JSON.stringify({ pass, fail, timeout, total: files.length, done: results.length, results }, null, 2));
}

console.log(`\n==== SUITE: ${pass} pass / ${fail} fail / ${timeout} timeout of ${files.length} ====`);
for (const r of results.filter((x) => x.status !== 'pass')) console.log(`  ${r.status.toUpperCase()}: ${r.file}`);
process.exit(fail + timeout === 0 ? 0 : 1);
