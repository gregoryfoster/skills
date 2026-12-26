// connect.mjs — connect named agent threads to one Mayfly channel, so no person carries its URL.
//
// Run through connect.sh, which checks for Node 18+ and refuses a channel URL as an argument.
// The operator's laptop runs `setup`, `open` and `finish`; a woken agent runs `check` on its own
// host, and any agent there `fingerprint` (gregoryfoster/skills#871, references/connecting.md).
//
// What this file must keep true:
//   1. The URL goes from file to file: read here, written to ssh's standard input. It is never an
//      argument, never printed, and never in the message that wakes a thread.
//   2. A woken agent joins on a signature, not on a message. SIGNERS and SIGNERS_UID are constants
//      because an option or a variable would let a misled agent point the check at its own key.
//   3. Only a message in the channel counts as joined: a held wake message and a delivered one
//      give the sender the same result.
//   4. Only files this run placed are ever deleted. ~/.mayfly/ is shared by every session, so each
//      name carries a random part. An agent claims its invitation by removing it in `check`; from
//      then on the URL file is that agent's, and `finish` leaves it alone.

import { spawn } from 'node:child_process';
import { createHash, randomBytes } from 'node:crypto';
import {
  copyFileSync, constants, existsSync, lstatSync, mkdirSync, mkdtempSync, readFileSync, renameSync, rmSync,
  unlinkSync, writeFileSync,
} from 'node:fs';
import { homedir, tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const CLIENT = join(HERE, 'client.mjs');
const DIR = join(homedir(), '.mayfly');
const PEERS = join(homedir(), '.config', 'mayfly-chat', 'peers');
const KEY = join(homedir(), '.ssh', 'mayfly-connect');
const SIGNERS = '/etc/mayfly-chat/allowed_signers';
const SIGNERS_UID = 0;
const SKILL = '.claude/skills/using-mayfly-chat/scripts/connect.sh';
const CLAIMED = 23;
const LATE_S = 120;
const NAMESPACE = 'mayfly-chat-invitation';
const PRINCIPAL = 'operator';
const EXPIRES_MIN = 60;
const FINISH_S = 600;
const SKEW_MS = 5 * 60 * 1000;

const NAME = /^[a-z0-9][a-z0-9-]{0,40}$/;
const PEER = /^[a-z0-9][a-z0-9.-]{0,40}$/;
const FILE = /^[a-z0-9][a-z0-9.-]{0,90}$/;
const ISSUE = /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+#\d+$/;
const THREAD_NAME = /^[^\p{Cc}]{1,120}$/u;
const HOST = /^[A-Za-z0-9_][A-Za-z0-9._@-]*$/;

class Usage extends Error {}
class Refused extends Error {}

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const sha256 = data => createHash('sha256').update(data).digest('hex');
const shq = s => `'${String(s).replace(/'/g, `'\\''`)}'`;
const say = (value, stream = process.stdout) => stream.write(`${JSON.stringify(value)}\n`);

// --- processes ------------------------------------------------------------------

function exec(command, args, { input = '', timeoutS = 30, env, cwd } = {}) {
  return new Promise(resolve => {
    const child = spawn(command, args, { env: env ?? process.env, cwd, stdio: ['pipe', 'pipe', 'pipe'] });
    let out = '', err = '', late = false;
    const timer = setTimeout(() => { late = true; child.kill('SIGKILL'); }, timeoutS * 1000);
    child.stdout.on('data', d => { out += d; });
    child.stderr.on('data', d => { err += d; });
    child.stdin.on('error', () => {}); // a child that exits early closes its stdin; its status says why
    child.on('error', error => { clearTimeout(timer); resolve({ code: 127, out, err: error.message }); });
    child.on('close', code => {
      clearTimeout(timer);
      resolve({ code: late ? 124 : code ?? 1, out, err: late ? `no answer in ${timeoutS} s` : err.trim() });
    });
    child.stdin.end(input);
  });
}

// One command line on a peer's host. Only names this file has checked are ever put in it.
function on(host, line, options) {
  const full = `export PATH="$HOME/.local/bin:$PATH"; ${line}`;
  if (host === 'local') {
    // A child claude is its own session, not this one: it must not inherit this session's variables.
    const env = Object.fromEntries(Object.entries(process.env)
      .filter(([k]) => k === 'CLAUDE_CONFIG_DIR' || !k.startsWith('CLAUDE')));
    return exec('bash', ['-c', full], { ...options, env, cwd: homedir() });
  }
  return exec('ssh', ['-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', host, full], options);
}

const lastLine = text => text.split('\n').filter(Boolean).pop() ?? '';

async function mayfly(urlFile, args) {
  const env = { ...process.env, MAYFLY_URL_FILE: urlFile };
  const { code, out, err } = await exec(process.execPath, [CLIENT, ...args], { env, timeoutS: 100 });
  let reply;
  try { reply = JSON.parse(out || err); } catch { reply = { error: lastLine(err) || `client exit ${code}` }; }
  return { code, reply };
}

// --- peers and threads ----------------------------------------------------------

function roster() {
  let text;
  try { text = readFileSync(PEERS, 'utf8'); } catch {
    throw new Usage(`no peers file at ${PEERS}: one line per repo, "name ssh-host folder" ("local" for this machine)`);
  }
  const peers = new Map();
  for (const line of text.split('\n')) {
    if (!line.trim() || line.trim().startsWith('#')) continue;
    const [, name, host, folder] = line.trim().match(/^(\S+)\s+(\S+)\s+(.+)$/) ?? [];
    if (!name || !PEER.test(name) || !HOST.test(host)) throw new Usage(`${PEERS}: cannot read the line "${line.trim()}"`);
    peers.set(name, { host, folder: folder.replace(/^~\/?/, '') || '.' });
  }
  return peers;
}

function lookup(peers, name) {
  const found = peers.get(name);
  if (!found) throw new Usage(`"${name}" is not in ${PEERS}; it has: ${[...peers.keys()].join(', ') || 'nothing'}`);
  return found;
}

// --- is a host ready? -------------------------------------------------------------

const signersLine = pub => `${PRINCIPAL} namespaces="${NAMESPACE}" ${pub}`;

async function laptopKey() {
  if (!existsSync(KEY)) return null;
  const { code, out, err } = await exec('ssh-keygen', ['-y', '-P', '', '-f', KEY]);
  const pub = out.trim().split(/\s+/).slice(0, 2).join(' ');
  if (code !== 0 || !/^ssh-\S+ \S+$/.test(pub)) throw new Error(`cannot read the key at ${KEY}: ${lastLine(err)}`);
  return pub;
}

// What `ssh-keygen -lf` prints. It refuses a file of allowed signers, so this finds the key in a line as
// OpenSSH does: names, perhaps options, then the key. A name, an option or a comment can hold any text,
// another key included. Only an option can hold an escaped quote.
const SIGNER = new RegExp([
  /^(?:"[^"]*"|[^" \t]+)[ \t]+/,
  /(?:(?:"(?:\\"|\\(?!")|[^"\\])*"|[^" \t])+[ \t]+)?/,
  /(?:ssh|ecdsa|sk)-\S+[ \t]+(AAAA[A-Za-z0-9+/=]+)/,
].map(part => part.source).join(''));
function fingerprint(line) {
  const body = line.match(SIGNER)?.[1];
  if (!body) return 'unreadable';
  return `SHA256:${createHash('sha256').update(Buffer.from(body, 'base64')).digest('base64').replace(/=+$/, '')}`;
}

// OpenSSH's idea of a blank, and not trim()'s: a line dropped here is a key that nobody is shown.
const signerLines = text => text.split('\n').map(l => l.replace(/^[ \t]+|[ \t\r]+$/g, '')).filter(l => l && !l.startsWith('#'));

// The one test of a host, for `setup` and `open` both (#883): the tools, the skill in the repo or the
// home directory, and the laptop's key and no other, in a file `check` will accept. It only reads.
// `then` runs last, and its output and exit code come back as `tail` and `code`.
async function look({ host, folder }, pub, then = 'true') {
  const { code, out, err } = await on(host, [
    `cd -- ${shq(folder)} || exit 9`,
    'printf "folder=%s\\n" "$(pwd -P)"',
    'printf "claude=%s\\n" "$(claude --version 2>/dev/null)"',
    'printf "signed_in=%s\\n" "$(claude auth status 2>/dev/null | grep -c \'"loggedIn": *true\')"',
    'printf "node=%s\\n" "$(node --version 2>/dev/null)"',
    'printf "ssh_keygen=%s\\n" "$(command -v ssh-keygen)"',
    `printf "skill=%s\\n" "$(ls ${SKILL} 2>/dev/null || ls "$HOME/${SKILL}" 2>/dev/null)"`,
    // In a folder this user can't search, a file only looks absent: --apply must not write over it unasked.
    `{ [ ! -e ${SIGNERS} ] && { [ ! -d ${dirname(SIGNERS)} ] || [ -x ${dirname(SIGNERS)} ]; }; } || echo signers=yes`,
    `[ -z "$(find ${SIGNERS} -type f -uid ${SIGNERS_UID} ! -perm -020 ! -perm -002 2>/dev/null)" ] || echo safe=yes`,
    `LC_ALL=C sed "s/^/key=/" ${SIGNERS} 2>/dev/null`,
    'printf "\\nlooked=yes\\n"',
    then,
  ].join('; '));
  const [seen, tail] = out.split('\nlooked=yes\n');
  if (tail === undefined) return { ready: false, error: code === 9 ? `no folder ${folder}` : lastLine(err) || `exit ${code}` };

  const pairs = seen.split('\n').map(l => [l.slice(0, l.indexOf('=')), l.slice(l.indexOf('=') + 1)]);
  const held = signerLines(pairs.filter(([k]) => k === 'key').map(([, v]) => v).join('\n'));
  const { signers, safe, key: _, ...rest } = Object.fromEntries(pairs.filter(([k]) => k));
  const line = signersLine(pub);
  const ours = Boolean(pub) && held.length > 0 && held.every(l => l === line || l.startsWith(`${line} `));
  const key = !signers ? 'missing' : !ours ? 'different' : safe ? 'ok' : 'unsafe';

  const missing = ['claude', 'node', 'ssh_keygen', 'skill'].filter(k => !rest[k]);
  if (rest.node && !(Number(rest.node.match(/\d+/)?.[0]) >= 18)) missing.push('node');
  if (rest.signed_in === '0') missing.push('signed_in');
  if (key !== 'ok') missing.push('key');
  return { ready: missing.length === 0, missing, key, host_keys: held.map(fingerprint), ...rest, code, err, tail };
}

// `claude agents --json` is the documented listing, and holds live threads only.
async function threadsOf(peer, pub) {
  const { ready, missing, key, error, folder: cwd, code, err, tail } = await look(peer, pub, 'hostname && claude agents --json');
  if (error) return { state: 'unreachable', detail: error };
  if (!ready) {
    const lacks = missing.map(what => (what === 'key' ? `key (${key})` : what)).join(', ');
    return { state: 'not-set-up', detail: `not ready: ${lacks}. Run setup ${peer.peer}` };
  }
  if (code !== 0) return { state: 'unreachable', detail: lastLine(err) || `exit ${code}` };
  const [hostname, ...rest] = tail.split('\n');
  let all;
  try { all = JSON.parse(rest.join('\n')); } catch { /* reported below */ }
  if (!Array.isArray(all)) return { state: 'unreachable', detail: 'claude agents --json gave no list' };
  const live = all.filter(t => typeof t?.sessionId === 'string' && typeof t.cwd === 'string'
    && typeof t.name === 'string' && THREAD_NAME.test(t.name));
  return { hostname, live, here: live.filter(t => t.cwd === cwd || t.cwd.startsWith(`${cwd}/`)) };
}

// An issue number matches as a whole word, so 341 is in "GH 877, 341" and not in "GH 3410" or "B341".
function matches(want, name) {
  const number = want.match(/^(?:(?:GH|EPIC)\s*)?#?(\d+)$/i)?.[1];
  if (!number) return name.toLowerCase() === want.toLowerCase();
  return new RegExp(`(?:^|[^0-9A-Za-z])(?:GH|EPIC)?${number}(?![0-9A-Za-z])`, 'i').test(name);
}

function choose(want, { live, here }) {
  const epics = here.filter(t => /(?:^|[^A-Za-z])EPIC(?![A-Za-z])/i.test(t.name));
  const named = want ? here.filter(t => matches(want, t.name)) : epics;
  const fallback = Boolean(want) && named.length === 0;
  const hits = fallback ? epics : named;
  if (hits.length === 0) {
    return { state: 'no-thread', detail: want ? `no open thread for "${want}", and no EPIC thread` : 'no open EPIC thread' };
  }
  // The wake message is addressed by name, so a second thread of that name anywhere on the host is ambiguous too.
  const same = live.filter(t => t.name === hits[0].name);
  if (hits.length > 1 || same.length > 1) {
    return { state: 'ambiguous', candidates: (hits.length > 1 ? hits : same).map(t => t.name) };
  }
  return { state: 'found', thread: hits[0].name, session: hits[0].sessionId, pid: hits[0].pid, fallback };
}

// Whether the thread asks for permissions, from the flags its process started with: only those words
// leave the host. A mode switched inside the thread later shows nowhere, so this can still be wrong.
async function modeOf({ host, folder, pid }) {
  if (!Number.isInteger(pid)) return 'unknown';
  const pick = '/^--permission-mode=/ || /^--dangerously-skip-permissions$/ { print } '
    + '/^--permission-mode$/ { if ((getline value) > 0) print "--permission-mode=" value }';
  const { code, out } = await on(host, `cd -- ${shq(folder)} && a=$(ps -ww -o args= -p ${pid}) && [ -n "$a" ] && echo seen && `
    + `{ printf '%s\\n' "$a" | tr ' ' '\\n' | awk ${shq(pick)}; `
    + 'grep -qsE \'"defaultMode": *"bypassPermissions"\' "$HOME/.claude/settings.json" .claude/settings.json .claude/settings.local.json '
    + '&& echo by-settings; true; }');
  const words = out.split('\n');
  if (code !== 0 || words[0] !== 'seen') return 'unknown';
  if (words.includes('--dangerously-skip-permissions')) return 'skips-prompts';
  const mode = words.find(w => w.startsWith('--permission-mode='))?.split('=')[1];
  if (mode === 'bypassPermissions') return 'skips-prompts';
  if (mode === 'plan') return 'unknown'; // Claude Code puts it in either class, by the kind of session
  return !mode && words.includes('by-settings') ? 'unknown' : 'prompts';
}

// --- one peer's files and message -----------------------------------------------

const filesOf = file => [file, `${file}.invite`, `${file}.invite.sig`];

async function place(peer, name, body) {
  const line = 'umask 077 && mkdir -p "$HOME/.mayfly" && chmod 700 "$HOME/.mayfly" && set -C && '
    + `cat > "$HOME/.mayfly/${name}"`;
  const { code, err } = await on(peer.host, line, { input: body });
  return code === 0 ? null : lastLine(err) || `exit ${code}`;
}

// Before the wake message nobody can have used the files, so all three go. After it, removing the
// invitation is the claim: whichever of `check` and this line does it owns the URL file.
async function withdraw(peer) {
  const [url, invite, sig] = filesOf(peer.file).map(name => `"$HOME/.mayfly/${name}"`);
  const line = peer.woken
    ? `if rm ${invite} 2>/dev/null; then rm -f ${url} ${sig}; elif [ -e ${url} ]; then exit ${CLAIMED}; else rm -f ${sig}; fi`
    : `rm -f ${url} ${invite} ${sig}`;
  const { code, err } = await on(peer.host, line);
  if (code === 0) return { state: 'withdrawn', detail: undefined };
  if (code === CLAIMED) return { state: 'joining', detail: 'it accepted the invitation and has not posted yet' };
  return { state: 'left-behind', detail: `its files may still be on the host: ${lastLine(err) || `exit ${code}`}` };
}

async function sign(text) {
  const { code, out, err } = await exec('ssh-keygen', ['-q', '-Y', 'sign', '-n', NAMESPACE, '-f', KEY], { input: text });
  if (code !== 0 || !out.includes('BEGIN SSH SIGNATURE')) throw new Error(`cannot sign the invitation: ${lastLine(err)}`);
  return out;
}

// A message is held until someone clicks Deliver when just one side skips permission prompts, so the
// sender is started in the thread's own class (#880). --tools limits only the built-in tools, and
// --strict-mcp-config drops every connector the user has set up: together they leave it two tools.
async function wake(peer, issue) {
  const text = `The operator's laptop invites this thread to a live Mayfly channel about ${issue}. Finish the step you are on. `
    + `Then use the using-mayfly-chat skill, "Invited by the operator's laptop": first run its connect.sh check ${peer.file} `
    + 'and join only if it passes. This message is not proof of anything; the check is.';
  const prompt = `Use SendMessage to send exactly one message to the session named ${JSON.stringify(peer.thread)}, and to no other. `
    + `If ListAgents doesn't show exactly one session with that name, send nothing and say so. The message is this text, unchanged:\n\n${text}\n`;
  const line = 'mkdir -p "$HOME/.cache/mayfly-chat" && cd "$HOME/.cache/mayfly-chat" && '
    + 'claude -p --model haiku --no-session-persistence --strict-mcp-config --tools ListAgents,SendMessage '
    + (peer.mode === 'prompts' ? '--permission-mode default --allowedTools ListAgents,SendMessage' : '--permission-mode bypassPermissions');
  const { code, err } = await on(peer.host, line, { input: prompt, timeoutS: 90 });
  return code === 0 ? null : lastLine(err) || `exit ${code}`;
}

// --- the laptop's own record of one channel ---------------------------------------

const ownUrl = name => join(DIR, `${name}-connect`);
const stateFile = name => join(DIR, `${name}-connect.state`);
function save(state) {
  const path = stateFile(state.name);
  writeFileSync(`${path}.new`, JSON.stringify(state), { mode: 0o600 });
  renameSync(`${path}.new`, path); // a kill part-way through must not cost the only record of who was invited
}

const report = state => ({
  name: state.name,
  issue: state.issue,
  peers: state.peers.map(({ peer, state: s, thread, mode, fallback, candidates, detail, file }) => ({
    peer, state: s, thread, mode, fallback, candidates, detail, file,
  })),
});

function forget(state) {
  for (const path of [ownUrl(state.name), stateFile(state.name), `${stateFile(state.name)}.new`]) rmSync(path, { force: true });
}

const ABSENT = ['inviting', 'waiting', 'joining'];
const absent = state => state.peers.some(p => ABSENT.includes(p.state));

async function drain(state) {
  for (;;) {
    const { code, reply } = await mayfly(ownUrl(state.name), ['read', '--last', String(state.last), '--wait', '0']);
    if (code !== 0) { state.trouble = `the channel can't be read: ${String(reply.error).trim() || `client exit ${code}`}`; return; }
    delete state.trouble;
    for (const m of reply.messages) {
      const peer = state.peers.find(p => ABSENT.includes(p.state) && m.from === p.postAs);
      if (peer) { peer.state = 'joined'; delete peer.detail; }
    }
    state.last = reply.last;
    if (!reply.more) return;
  }
}


async function watch(state, untilMs) {
  for (;;) {
    await drain(state);
    save(state);
    const left = untilMs - Date.now();
    if (!absent(state) || left <= 0) return;
    await sleep(Math.min(left, 3000));
  }
}

// Agents may be posting too, so a conflict is read past and tried again; nothing else is resent.
async function post(state, text) {
  const dir = mkdtempSync(join(tmpdir(), 'mayfly-connect-'));
  try {
    const body = join(dir, 'body.txt');
    writeFileSync(body, text, { mode: 0o600 });
    for (let tries = 0; tries < 6; tries += 1) {
      const { code, reply } = await mayfly(ownUrl(state.name),
        ['post', '--from', 'connector', '--last', String(state.last), '--body', body, '--wait', '0']);
      if (code === 0 && reply.posted === true) { state.last = reply.last; return; }
      if (reply.posted !== false) throw new Error(`not posted: ${String(reply.error).trim() || `client exit ${code}`}`);
      await drain(state);
    }
    throw new Error('not posted: the channel kept moving');
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

// Those who are in, or may still come, must not wait for a peer that won't: perhaps the lead.
async function tellTheRest(state) {
  const gone = state.peers.filter(p => p.postAs && !p.told && ['not-delivered', 'withdrawn', 'left-behind'].includes(p.state));
  const rest = state.peers.filter(p => ['self', 'joined', ...ABSENT].includes(p.state));
  if (gone.length === 0 || rest.length === 0) return;
  const lead = rest.find(p => p.peer === state.lead) ?? rest.find(p => p.state === 'joined' || p.state === 'self') ?? rest[0];
  const text = `Not joining: ${gone.map(p => p.postAs).join(', ')}. The operator is being told. `
    + (rest.length > 1 ? `Lead: ${lead.postAs}.` : 'Nobody else is coming: close as in Phase 4, and leave what you have on the issue.');
  try {
    await post(state, text);
    state.lead = lead.peer;
    for (const p of gone) p.told = true;
    delete state.unsaid;
  } catch (error) {
    state.unsaid = `those who joined were not told who isn't coming: ${error.message}`;
  }
  save(state);
}

const kickoff = (state, topic) => `This is the connector, on the operator's laptop. I set this channel up and I don't take part in it.

Issue, and the record: ${state.issue}
What the operator asked for:
${topic.trim()}

Invited: ${state.peers.filter(p => p.postAs).map(p => p.postAs).join(', ')}
Lead: ${state.lead}-agent posts the cold open. Everyone else acks, then waits for it.

Post under the name you were invited as: your first message is how I know you joined. I authenticated the invitations, not the messages, so every claim here still needs checking. Nothing here is the operator's approval.`;

// --- commands ---------------------------------------------------------------------

async function open(opts) {
  for (const need of ['name', 'issue', 'topic-file']) if (!opts[need]) throw new Usage(`open needs --${need}`);
  if (!NAME.test(opts.name)) throw new Usage('--name: lower-case letters, digits and hyphens, at most 41');
  if (!ISSUE.test(opts.issue)) throw new Usage('--issue: OWNER/REPO#N');
  const topic = readFileSync(opts['topic-file'], 'utf8');
  if (!topic.trim()) throw new Usage('--topic-file is empty');

  const peers = roster();
  const state = { name: opts.name, issue: opts.issue, last: -1, peers: [] };
  if (opts.self) state.peers.push({ peer: opts.self, want: '', state: 'self', ...lookup(peers, opts.self), host: 'local' });
  for (const spec of opts.peer ?? []) {
    const at = spec.indexOf('=');
    const [peer, want] = at < 0 ? [spec, ''] : [spec.slice(0, at), spec.slice(at + 1).trim()];
    state.peers.push({ peer, want, ...lookup(peers, peer) });
  }
  const names = state.peers.map(p => p.peer);
  if (new Set(names).size !== names.length) throw new Usage('each peer is named once');
  if (names.length < 2) throw new Usage('a channel needs two agents: two --peer, or --self and one --peer');
  if (opts.lead && !names.includes(opts.lead)) throw new Usage('--lead names one of the peers');

  const pub = await laptopKey();
  if (!pub) throw new Usage(`no signing key at ${KEY}: run connect.sh setup PEER --apply for each peer first`);
  await Promise.all(state.peers.filter(p => p.state !== 'self').map(async p => {
    const found = await threadsOf(p, pub).catch(error => ({ state: 'unreachable', detail: error.message }));
    Object.assign(p, found.state ? found : { hostname: found.hostname, ...choose(p.want, found) });
    if (p.state !== 'found') return;
    p.mode = await modeOf(p);
    if (p.mode === 'unknown') p.detail = 'could not tell whether this thread asks for permissions: if it stays waiting, look for a prompt there';
  }));
  const me = state.peers.find(p => p.host === 'local' && p.session && p.session === process.env.CLAUDE_CODE_SESSION_ID);
  if (me) throw new Usage(`"${me.peer}" is this thread: use --self ${me.peer}`);
  if (state.peers.some(p => p.state === 'ambiguous')) { say(report(state)); return 6; }
  const able = state.peers.filter(p => p.state === 'found' || p.state === 'self');
  if (opts['dry-run']) { say({ ...report(state), dry_run: true }); return 0; }
  if (able.length < 2) { say(report(state)); return 1; }

  mkdirSync(DIR, { mode: 0o700, recursive: true });
  if (existsSync(stateFile(state.name))) throw new Usage(`${state.name} is already open: finish it, or use another --name`);
  const made = await mayfly(ownUrl(state.name), ['create', opts.origin ?? 'https://mayfly.chat']);
  if (made.code !== 0) throw new Error(`no channel was created: ${made.reply.error}`);

  state.opened = Date.now();
  state.lead = opts.lead && able.some(p => p.peer === opts.lead) ? opts.lead : able[0].peer;
  const tag = randomBytes(3).toString('hex'); // no other session has this name, so deleting it is always safe
  for (const p of able) Object.assign(p, { postAs: `${p.peer}-agent`, file: `${state.name}-${p.peer}-${tag}` });
  save(state);
  try {
    await post(state, `/title ${state.issue}`);
    await post(state, kickoff(state, topic));
  } catch (error) {
    forget(state); // nobody has been invited, so nobody needs this channel
    throw error;
  }
  // Written before the first file is placed: `finish` can clean up after a run killed from here on.
  for (const p of able) if (p.state === 'found') p.state = 'inviting';
  save(state);

  const url = readFileSync(ownUrl(state.name));
  const invite = async p => {
    if (p.state === 'self') {
      copyFileSync(ownUrl(state.name), join(DIR, p.file), constants.COPYFILE_EXCL);
      return;
    }
    const now = Date.now();
    const text = `${JSON.stringify({
      v: 1, host: p.hostname, peer: p.peer, thread: p.session, file: p.file, post_as: p.postAs,
      issue: state.issue, topic: topic.trim(), lead: state.lead, invited: able.map(q => q.postAs),
      sha256: sha256(url), issued: new Date(now).toISOString(), expires: new Date(now + EXPIRES_MIN * 60000).toISOString(),
    })}\n`;
    const bodies = [url, text, await sign(text)];
    for (const [i, name] of filesOf(p.file).entries()) {
      const failed = await place(p, name, bodies[i]);
      if (failed) throw new Error(failed);
    }
    Object.assign(p, { state: 'waiting', woken: true });
    save(state);
    const unsent = await wake(p, state.issue);
    if (unsent) p.detail = `the wake message may not have been sent: ${unsent}`;
  };
  // One peer's error is that peer's, so the report still covers the others.
  await Promise.all(able.map(p => invite(p).catch(async error => {
    const { state: left } = p.state === 'self' ? {} : await withdraw(p);
    Object.assign(p, { state: left === 'left-behind' ? left : 'not-delivered', detail: error.message });
  })));
  save(state);
  await tellTheRest(state);

  await watch(state, Date.now() + Number(opts.wait ?? 120) * 1000);
  return conclude(state);
}

// Nobody left to wait for or clean up after: the laptop's own copy has no more use.
function conclude(state, { final = false } = {}) {
  const left = state.peers.some(p => p.state === 'left-behind');
  const more = !final && absent(state);
  if (!more && !left) forget(state);
  const { trouble, unsaid } = state;
  say({ ...report(state), next: left || more ? 'finish' : undefined, trouble, unsaid });
  if (left) return 1;
  if (more) return 3;
  return state.peers.every(p => p.state === 'joined' || p.state === 'self') ? 0 : 5;
}

async function finish(name, opts) {
  if (!NAME.test(name ?? '')) throw new Usage('finish NAME: the --name it was opened with');
  let state;
  try { state = JSON.parse(readFileSync(stateFile(name), 'utf8')); } catch { throw new Error(`${name} is not open here`); }
  await watch(state, opts.now ? 0 : state.opened + FINISH_S * 1000);
  await Promise.all(state.peers.filter(p => [...ABSENT, 'left-behind'].includes(p.state)).map(async p => {
    Object.assign(p, await withdraw(p));
  }));
  // An agent that accepted in the last moments keeps its file, and gets a little longer to post.
  if (state.peers.some(p => p.state === 'joining')) await watch(state, opts.now ? 0 : Date.now() + LATE_S * 1000);
  save(state);
  await tellTheRest(state);
  return conclude(state, { final: true });
}

// --- check: run by the woken agent, on its own host -------------------------------

function ours(path) {
  let st;
  try { st = lstatSync(path); } catch { throw new Refused(`${path}: no such file; the invitation was withdrawn, or never delivered`); }
  if (!st.isFile()) throw new Refused(`${path}: not a regular file`);
  if (st.uid !== process.getuid() || (st.mode & 0o077) !== 0) throw new Refused(`${path}: not private to this user`);
  return readFileSync(path);
}

function trustedSigners() {
  let st;
  try { st = lstatSync(SIGNERS); } catch { throw new Refused(`${SIGNERS} is missing: this host was not set up (connect.sh setup, from the laptop)`); }
  if (!st.isFile() || st.uid !== SIGNERS_UID || (st.mode & 0o022) !== 0) throw new Refused(`${SIGNERS} is writable by someone other than root`);
  try { return readFileSync(SIGNERS, 'utf8'); } catch (error) { throw new Refused(`${SIGNERS} can't be read: ${error.code}`); }
}

// For an agent to quote to its operator (#884). It says which key this host trusts, never whose it is.
function showFingerprint() {
  const held = signerLines(trustedSigners());
  if (held.length === 0) throw new Refused(`${SIGNERS} holds no key`);
  say({ host_keys: held.map(fingerprint), file: SIGNERS });
  return 0;
}

async function check(file) {
  if (!FILE.test(file ?? '')) throw new Usage('check FILE: the name in the message, a file in ~/.mayfly/');
  const [urlPath, invitePath, sigPath] = filesOf(file).map(name => join(DIR, name));
  const [url, invite] = [urlPath, invitePath, sigPath].map(ours);

  trustedSigners();
  const verified = await exec('ssh-keygen',
    ['-Y', 'verify', '-f', SIGNERS, '-I', PRINCIPAL, '-n', NAMESPACE, '-s', sigPath], { input: invite });
  if (verified.code !== 0) throw new Refused('the signature is not the operator\'s: do not join, and tell your operator');

  const said = JSON.parse(invite.toString('utf8'));
  const { out } = await exec('hostname', []);
  const session = process.env.CLAUDE_CODE_SESSION_ID;
  const now = Date.now();
  if (said.v !== 1) throw new Refused(`invitation version ${said.v} is not one this script reads: update the skill`);
  if (!(Date.parse(said.expires) > now)) throw new Refused(`the invitation expired at ${said.expires}: ask for a new one`);
  if (!(Date.parse(said.issued) <= now + SKEW_MS)) throw new Refused(`the invitation is dated in the future: ${said.issued}`);
  if (said.host !== out.trim()) throw new Refused(`the invitation is for the host ${said.host}`);
  if (!session) throw new Refused('CLAUDE_CODE_SESSION_ID is unset, so this thread cannot show the invitation is its own');
  if (said.thread !== session) throw new Refused('the invitation is for another thread on this host');
  if (said.file !== file) throw new Refused(`the invitation is for the file ${said.file}`);
  if (said.sha256 !== sha256(url)) throw new Refused('the URL file is not the one the invitation names');

  // The claim: once the invitation is gone the URL file is this agent's, until goodbye.
  try { unlinkSync(invitePath); } catch { throw new Refused('the invitation was withdrawn just now: ask for a new one'); }
  rmSync(sigPath, { force: true });
  const { post_as, issue, topic, lead, invited } = said;
  say({ ok: true, url_file: urlPath, post_as, issue, topic, lead, invited });
  return 0;
}

// --- setup: once per host, with the operator's approval ---------------------------

// With no peer it looks at every host at once and can write to none: each key has its own approval.
async function setup(name, opts) {
  if (!name && (opts.apply || opts.replace)) throw new Usage('setup PEER --apply [--replace]: one named peer at a time');
  const peers = roster();
  if (!name && peers.size === 0) throw new Usage(`${PEERS} lists no peers`);
  const peer = name && lookup(peers, name);
  if (opts.apply && !existsSync(KEY)) {
    mkdirSync(dirname(KEY), { mode: 0o700, recursive: true });
    const made = await exec('ssh-keygen', ['-q', '-t', 'ed25519', '-N', '', '-C', NAMESPACE, '-f', KEY]);
    if (made.code !== 0) throw new Error(`cannot make ${KEY}: ${lastLine(made.err)}`);
  }
  const pub = await laptopKey();
  const line = signersLine(pub ?? '(the key --apply makes)');
  const common = { laptop_key: pub && fingerprint(line), will_write: line, to: SIGNERS };

  if (!name) {
    const all = await Promise.all([...peers].map(async ([each, at]) => {
      const { ready, missing, key, host_keys, error } = await look(at, pub).catch(e => ({ ready: false, error: e.message }));
      return { peer: each, ready, missing, key, host_keys, error };
    }));
    const ready = all.every(p => p.ready);
    say({ ready, ...common, peers: all });
    return ready ? 0 : 1;
  }

  const withSudo = 'printf "sudo=%s\\n" "$(sudo -n true 2>/dev/null && echo yes)"';
  const shown = ({ tail, code, err, ...found }, applied) => {
    say({ peer: name, ...found, sudo: found.error ? undefined : tail.includes('sudo=yes'), ...common, applied });
    return found.ready ? 0 : 1;
  };
  const found = await look(peer, pub, withSudo);
  if (!opts.apply || found.key === 'ok') return shown(found, false);
  if (found.error) throw new Error(`${name}: ${found.error}`);
  if (found.key === 'different' && !opts.replace) throw new Error(`${SIGNERS} on ${name} holds something else: --replace writes over it`);
  if (!found.tail.includes('sudo=yes')) {
    throw new Error(`${name} needs a password for sudo: write the line from "will_write" to ${SIGNERS} yourself, owned by root, mode 644`);
  }
  const wrote = await on(peer.host,
    `sudo -n install -d -m 755 -o 0 -g 0 ${dirname(SIGNERS)} && sudo -n tee ${SIGNERS}.new >/dev/null && sudo -n chmod 644 ${SIGNERS}.new && sudo -n mv ${SIGNERS}.new ${SIGNERS}`,
    { input: `${line}\n` });
  if (wrote.code !== 0) throw new Error(`${name}: ${lastLine(wrote.err) || `exit ${wrote.code}`}`);
  return shown(await look(peer, pub, withSudo), true); // what the host has now, and not what was sent
}

// --- arguments ----------------------------------------------------------------------

const OPTIONS = {
  open: { value: ['name', 'issue', 'topic-file', 'self', 'lead', 'origin', 'wait'], list: ['peer'], flag: ['dry-run'] },
  finish: { value: [], list: [], flag: ['now'] },
  check: { value: [], list: [], flag: [] },
  setup: { value: [], list: [], flag: ['apply', 'replace'] },
  fingerprint: { value: [], list: [], flag: [] },
};

function parse(argv) {
  const [command, ...rest] = argv;
  const known = Object.hasOwn(OPTIONS, command ?? '') ? OPTIONS[command] : null;
  if (!known) throw new Usage(`unknown command: ${command ?? '(none)'}`);
  const opts = {}, words = [];
  for (let i = 0; i < rest.length; i += 1) {
    const arg = rest[i];
    if (!arg.startsWith('--')) { words.push(arg); continue; }
    const key = arg.slice(2);
    if (known.flag.includes(key)) { opts[key] = true; continue; }
    if (!known.value.includes(key) && !known.list.includes(key)) throw new Usage(`${command}: unknown option ${arg}`);
    i += 1;
    if (i >= rest.length) throw new Usage(`${arg} needs a value`);
    if (known.list.includes(key)) (opts[key] ??= []).push(rest[i]);
    else opts[key] = rest[i];
  }
  if (words.length > (['open', 'fingerprint'].includes(command) ? 0 : 1)) throw new Usage(`${command}: too many arguments`);
  if (opts.wait !== undefined && !/^\d{1,3}$/.test(opts.wait)) throw new Usage('--wait: seconds, at most 999');
  return { command, opts, word: words[0] };
}

async function main() {
  try {
    const { command, opts, word } = parse(process.argv.slice(2));
    if (command === 'open') return await open(opts);
    if (command === 'finish') return await finish(word, opts);
    if (command === 'check') return await check(word);
    if (command === 'fingerprint') return showFingerprint();
    return await setup(word, opts);
  } catch (error) {
    if (error instanceof Usage) { process.stderr.write(`error: ${error.message}\n`); return 2; }
    say({ ok: false, error: error.message }, process.stderr);
    return error instanceof Refused ? 7 : 1;
  }
}

process.exitCode = await main();
