// Loopback-only Chat fixture for two shell clients. No external model or API key.
import { execFileSync, spawn } from 'node:child_process';
import { once } from 'node:events';
import fs from 'node:fs';
import http from 'node:http';

const [, , client, task] = process.argv;
if (!fs.existsSync('/.dockerenv') || !['pi', 'minimal'].includes(client)) process.exit(2);
const shell = { type: 'function', function: { name: 'bash', description: 'Run a shell command',
  parameters: { type: 'object', properties: { command: { type: 'string' } }, required: ['command'] } } };

function decision(messages, turn) {
  const results = messages.filter(m => m.role === 'tool').map(m =>
    (typeof m.content === 'string' ? m.content : m.content.map(p => p.text).join('')).trim());
  if (results.length !== turn || turn >= 4) throw Error('unexpected trajectory');
  let command;
  if (turn === 0) command = 'cat value.txt';
  else if (turn === 1 && /^\d+$/.test(results[0]))
    command = `printf '%d\\n' ${Number(results[0]) + 1} > value.txt && cp value.txt report.txt && echo written`;
  else if (turn === 2 && results[1] === 'written') command = 'cmp value.txt report.txt && echo verified';
  else if (turn === 3 && results[2] === 'verified') return { role: 'assistant', content: 'Files match.' };
  else throw Error('missing tool feedback');
  return { role: 'assistant', tool_calls: [{ type: 'function', id: `call_${turn}`,
    function: { name: 'bash', arguments: JSON.stringify({ command }) } }] };
}

let turns = 0;
const server = http.createServer(async (req, res) => {
  try {
    if (req.method !== 'POST' || req.url !== '/v1/chat/completions') throw Error('wrong endpoint');
    let body = '';
    for await (const chunk of req) {
      body += chunk;
      if (body.length > 262144) throw Error('request overflow');
    }
    const { messages, tools, stream, model } = JSON.parse(body);
    if (model !== 'fixture' || !tools.some(t => t.function.name === 'bash')) throw Error('missing shell');
    const reply = decision(messages, turns++);
    const finish_reason = reply.tool_calls ? 'tool_calls' : 'stop';
    const envelope = { id: `response_${turns}`, created: 1, model };
    if (stream) {
      if (reply.tool_calls) reply.tool_calls[0].index = 0;
      res.writeHead(200, { 'Content-Type': 'text/event-stream' });
      for (const choice of [{ index: 0, delta: reply, finish_reason: null }, { index: 0, delta: {}, finish_reason }]) {
        res.write(`data: ${JSON.stringify({ ...envelope, object: 'chat.completion.chunk', choices: [choice] })}\n\n`);
      }
      res.end('data: [DONE]\n\n');
    } else {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ ...envelope, object: 'chat.completion', choices: [{ index: 0, message: reply, finish_reason }] }));
    }
  } catch (error) {
    console.error(error.message);
    res.writeHead(400).end();
  }
});
server.listen(0, '127.0.0.1');
await once(server, 'listening');
const baseUrl = `http://127.0.0.1:${server.address().port}/v1`;

try {
  if (client === 'pi') {
    const dir = fs.mkdtempSync('/tmp/pi-fixture-');
    const provider = { baseUrl, api: 'openai-completions', apiKey: 'dummy', models: [{ id: 'fixture' }] };
    fs.writeFileSync(`${dir}/models.json`, JSON.stringify({ providers: { fixture: provider } }));
    const proc = spawn('pi', ['--print', '--offline', '--no-session', '--no-extensions', '--no-skills',
      '--provider', 'fixture', '--model', 'fixture', '--tools', 'bash', '--', task],
      { stdio: ['ignore', 'ignore', 'inherit'], env: { PATH: process.env.PATH, HOME: dir, PI_CODING_AGENT_DIR: dir } });
    if ((await once(proc, 'exit'))[0] !== 0) throw Error('Pi client failed');
  } else {
    const messages = [{ role: 'user', content: task }];
    for (let i = 0; i < 4; i++) {
      const response = await fetch(`${baseUrl}/chat/completions`, { method: 'POST',
        headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ model: 'fixture', messages, tools: [shell] }) });
      if (!response.ok) throw Error('fixture failed');
      const { message } = (await response.json()).choices[0];
      if (!message.tool_calls) break;
      const [call] = message.tool_calls;
      const { command } = JSON.parse(call.function.arguments);
      const content = execFileSync('/bin/bash', ['-c', command], { encoding: 'utf8', timeout: 5000, maxBuffer: 4096 });
      messages.push(message, { role: 'tool', tool_call_id: call.id, content });
    }
  }
  if (turns !== 4) throw Error(`unexpected turn count: ${turns}`);
  console.log(JSON.stringify({ dispatches: turns, observations: 3 }));
} finally {
  server.close();
}
