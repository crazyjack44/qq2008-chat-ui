import { spawnSync } from 'node:child_process';

function probePython(cmd) {
  const res = spawnSync(cmd, ['--version'], { stdio: 'ignore' });
  return res.status === 0 && !res.error;
}

function resolvePython() {
  const explicit = (process.env.QQ2008_PYTHON_BIN || '').trim();
  if (explicit) return explicit;
  const candidates = process.platform === 'win32'
    ? ['python', 'py', 'python3']
    : ['python3', 'python'];
  for (const cand of candidates) {
    if (probePython(cand)) return cand;
  }
  return process.platform === 'win32' ? 'python' : 'python3';
}

const py = resolvePython();
const rawArgs = process.argv.slice(2);
const args = py === 'py' ? ['-3', ...rawArgs] : rawArgs;
const result = spawnSync(py, args, { stdio: 'inherit' });
if (result.error) {
  console.error(`Failed to run Python executable "${py}": ${result.error.message}`);
  process.exit(1);
}
process.exit(result.status ?? 0);
