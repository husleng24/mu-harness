// Disposable offline containers only. The agent sees neither the provider key
// nor the verifier. The external parent owns all model settings and metering.
import { spawn, spawnSync } from 'node:child_process';
import { once } from 'node:events';
import fs from 'node:fs';
import http from 'node:http';
import { homedir } from 'node:os';
import { createInterface } from 'node:readline';

const [, , client, task] = process.argv;
if (!fs.existsSync('/.dockerenv') || !['pi', 'codex', 'minimal'].includes(client)) process.exit(2);
const lines = createInterface({ input: process.stdin, crlfDelay: Infinity });
const replies = lines[Symbol.asyncIterator]();
const result = { dispatches: 0, observations: 0, stop: 'budget' };

async function exchange(request) {
  if (result.dispatches >= 20) throw Error('budget');
  result.dispatches++;
  result.observations = client === 'codex'
    ? request.input.filter(m => ['function_call_output', 'custom_tool_call_output'].includes(m.type)).length
    : request.messages.filter(m => m.role === 'tool').length;
  process.stdout.write(JSON.stringify(request) + '\n');
  const { value, done } = await replies.next();
  if (done) throw Error('closed');
  return JSON.parse(value);
}

async function minimal() {
  const tools = [{ type: 'function', function: { name: 'bash', description: 'Run a Bash command in the task directory.',
    parameters: { type: 'object', properties: { command: { type: 'string' } }, required: ['command'] } } }];
  const messages = [{ role: 'user', content: task }];
  result.tool_errors = 0;
  while (result.dispatches < 20) {
    const { message, finish_reason } = (await exchange({ messages, tools })).choices[0];
    if (finish_reason === 'stop' && !message.tool_calls?.length) {
      result.stop = 'complete';
      return;
    }
    if (finish_reason !== 'tool_calls' || !message.tool_calls?.length || message.tool_calls.length > 8) {
      result.stop = 'model';
      return;
    }
    messages.push(message);
    for (const call of message.tool_calls) {
      let content;
      try {
        const { command } = JSON.parse(call.function.arguments);
        if (call.function.name !== 'bash' || typeof command !== 'string') throw Error('invalid bash call');
        const r = spawnSync('/bin/bash', ['-c', command], { timeout: 30000, killSignal: 'SIGKILL',
          encoding: 'utf8', maxBuffer: 1048576, stdio: ['ignore', 'pipe', 'pipe'] });
        if (r.status !== 0 || r.error) result.tool_errors++;
        const text = (r.stdout ?? '') + (r.stderr ?? '');
        content = `Exit: ${r.error?.code ?? r.signal ?? r.status}\n` + text.slice(0, 16384) +
          (text.length > 16384 ? '\n[truncated]' : '');
      } catch {
        content = 'Invalid bash call';
        result.tool_errors++;
      }
      messages.push({ role: 'tool', tool_call_id: call.id, content });
      result.observations++;
    }
  }
}

// Translate the same complete Chat response into the SSE shape used by Pi.
function stream(res, reply) {
  const { id, created, model, usage } = reply;
  const { message, finish_reason } = reply.choices[0];
  message.tool_calls?.forEach((call, index) => { call.index = index; });
  res.writeHead(200, { 'Content-Type': 'text/event-stream' });
  for (const choice of [{ index: 0, delta: message, finish_reason: null }, { index: 0, delta: {}, finish_reason }]) {
    const chunk = { id, created, model, object: 'chat.completion.chunk', choices: [choice] };
    if (choice.finish_reason) chunk.usage = usage;
    res.write(`data: ${JSON.stringify(chunk)}\n\n`);
  }
  res.end('data: [DONE]\n\n');
}

// Codex consumes completed Responses items over SSE. Keep their native types,
// arguments, call IDs and reasoning intact when framing the metered response.
function responsesStream(res, reply) {
  res.writeHead(200, { 'Content-Type': 'text/event-stream' });
  let sequence = 0;
  function send(type, fields) {
    const event = { type, sequence_number: sequence++, ...fields };
    res.write(`event: ${type}\ndata: ${JSON.stringify(event)}\n\n`);
  }
  send('response.created', { response: { id: reply.id, status: 'in_progress' } });
  reply.output.forEach((item, output_index) => {
    const start = { ...item, status: 'in_progress' };
    if (start.content) start.content = [];
    if (start.arguments) start.arguments = '';
    if (start.input) start.input = '';
    send('response.output_item.added', { output_index, item: start });
    send('response.output_item.done', { output_index, item });
  });
  send('response.' + reply.status, { response: reply });
  res.end();
}

function startPi(url) {
  const dir = fs.mkdtempSync('/tmp/pi-home-');
  const provider = { baseUrl: `${url}/v1`, api: 'openai-completions',
    apiKey: 'local-placeholder', compat: { supportsStore: false, supportsDeveloperRole: false,
      requiresReasoningContentOnAssistantMessages: true, supportsReasoningEffort: true, thinkingFormat: 'deepseek' },
    models: [{ id: 'deepseek-flash', reasoning: true, thinkingLevelMap: { max: 'max' },
      contextWindow: 1000000, maxTokens: 16384 }] };
  fs.writeFileSync(`${dir}/models.json`, JSON.stringify({ providers: { bench: provider } }));
  return spawn(process.execPath, [`${import.meta.dirname}/pi/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js`,
    '--print', '--offline', '--no-session', '--no-extensions', '--no-skills', '--provider', 'bench',
    '--model', 'deepseek-flash', '--thinking', 'max', '--tools', 'read,write,edit,bash', '--', task],
    { stdio: 'ignore', env: { PATH: process.env.PATH, HOME: dir, PI_CODING_AGENT_DIR: dir,
      LD_LIBRARY_PATH: process.env.LD_LIBRARY_PATH } });
}

function startCodex(url) {
  // Only the disposable, disconnected task container grants write access.
  // Never reuse an account, a session, or a developer's Codex configuration.
  const dir = fs.mkdtempSync(`${homedir()}/.bench-codex-`);
  fs.writeFileSync(`${dir}/config.toml`, `model = "deepseek-flash"
model_provider = "bench"
model_reasoning_effort = "max"
model_catalog_json = "${import.meta.dirname}/codex/models.json"
web_search = "disabled"
approval_policy = "never"
check_for_update_on_startup = false
[features]
goals = false
view_image = false
[agents]
enabled = false
[model_providers.bench]
name = "DeepSeek"
wire_api = "responses"
base_url = "${url}"
request_max_retries = 0
stream_max_retries = 0
stream_idle_timeout_ms = 390000
`);
  return spawn(`${import.meta.dirname}/codex/codex`, ['exec', '--strict-config', '--ephemeral',
    '--skip-git-repo-check', '--sandbox', 'danger-full-access', '--', task], {
    stdio: 'ignore', env: { PATH: process.env.PATH, HOME: dir, CODEX_HOME: dir, TERM: 'dumb' } });
}

async function cli() {
  const codex = client === 'codex';
  const path = codex ? '/responses' : '/v1/chat/completions';
  let busy = false;
  let finish;
  result.stop = 'client_exit';
  const server = http.createServer(async (req, res) => {
    if (busy || req.method !== 'POST' || req.url !== path || result.stop !== 'client_exit') {
      res.writeHead(400).end();
      return;
    }
    if (result.dispatches >= 20) {
      result.stop = 'budget';
      res.writeHead(400).end();
      return;
    }
    busy = true;
    try {
      let body = '';
      req.setEncoding('utf8');
      for await (const chunk of req) {
        body += chunk;
        if (body.length > 1048576) throw Error('overflow');
      }
      if (Buffer.byteLength(body) > 1048576) throw Error('overflow');
      const request = JSON.parse(body);
      const reply = await exchange(request);
      finish = codex ? reply.status : reply.choices[0].finish_reason;
      if (codex && finish === 'incomplete') result.stop = 'model';
      if (codex) responsesStream(res, reply);
      else if (request.stream) stream(res, reply);
      else res.writeHead(200, { 'Content-Type': 'application/json' }).end(JSON.stringify(reply));
    } catch {
      result.stop = 'bridge';
      res.writeHead(400).end();
    } finally { busy = false; }
  });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  try {
    const url = `http://127.0.0.1:${server.address().port}`;
    const proc = codex ? startCodex(url) : startPi(url);
    const [code] = await once(proc, 'exit');
    if (result.stop === 'client_exit' && code === 0 && finish === (codex ? 'completed' : 'stop')) {
      result.stop = 'complete';
    }
  } finally { server.close(); }
}

try {
  if (client === 'minimal') await minimal();
  else await cli();
} finally {
  lines.close();
  process.stdin.destroy();
}
console.log(JSON.stringify(result));
