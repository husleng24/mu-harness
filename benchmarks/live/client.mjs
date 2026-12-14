// Disposable offline containers only. The agent sees neither the provider key
// nor the verifier. The external parent owns all model settings and metering.
import { spawn, spawnSync } from 'node:child_process';
import { once } from 'node:events';
import fs from 'node:fs';
import http from 'node:http';
import { createInterface } from 'node:readline';

const [, , client, task] = process.argv;
if (!fs.existsSync('/.dockerenv') || !['pi', 'minimal'].includes(client)) process.exit(2);
const lines = createInterface({ input: process.stdin, crlfDelay: Infinity });
const replies = lines[Symbol.asyncIterator]();
const result = { dispatches: 0, observations: 0, stop: 'budget' };

async function exchange(request) {
  if (result.dispatches >= 20) throw Error('budget');
  result.dispatches++;
  result.observations = request.messages.filter(m => m.role === 'tool').length;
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

async function pi() {
  let busy = false;
  let finish;
  const server = http.createServer(async (req, res) => {
    if (busy || req.method !== 'POST' || req.url !== '/v1/chat/completions' || result.dispatches >= 20) {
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
      const request = JSON.parse(body);
      const reply = await exchange(request);
      finish = reply.choices[0].finish_reason;
      if (request.stream) stream(res, reply);
      else res.writeHead(200, { 'Content-Type': 'application/json' }).end(JSON.stringify(reply));
    } catch {
      result.stop = 'bridge';
      res.writeHead(400).end();
    } finally { busy = false; }
  });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  try {
    const dir = fs.mkdtempSync('/tmp/pi-home-');
    const provider = { baseUrl: `http://127.0.0.1:${server.address().port}/v1`, api: 'openai-completions',
      apiKey: 'local-placeholder', compat: { supportsStore: false, supportsDeveloperRole: false,
        requiresReasoningContentOnAssistantMessages: true, supportsReasoningEffort: true, thinkingFormat: 'deepseek' },
      models: [{ id: 'deepseek-flash', reasoning: true, thinkingLevelMap: { max: 'max' },
        contextWindow: 1000000, maxTokens: 16384 }] };
    fs.writeFileSync(`${dir}/models.json`, JSON.stringify({ providers: { bench: provider } }));
    const proc = spawn(process.execPath, ['/tmp/bench/pi/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js',
      '--print', '--offline', '--no-session', '--no-extensions', '--no-skills', '--provider', 'bench',
      '--model', 'deepseek-flash', '--thinking', 'max', '--tools', 'read,write,edit,bash', '--', task],
      { stdio: 'ignore', env: { PATH: process.env.PATH, HOME: dir, PI_CODING_AGENT_DIR: dir,
        LD_LIBRARY_PATH: process.env.LD_LIBRARY_PATH } });
    const [code] = await once(proc, 'exit');
    if (result.stop === 'bridge') return;
    if (code === 0 && finish === 'stop') result.stop = 'complete';
    else if (result.dispatches < 20) result.stop = 'client_exit';
  } finally { server.close(); }
}

try {
  if (client === 'pi') await pi();
  else await minimal();
} finally {
  lines.close();
  process.stdin.destroy();
}
console.log(JSON.stringify(result));
