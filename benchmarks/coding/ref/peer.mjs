// Run in a separate, disposable container. Only the hosted parent performs inference.
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import fs from 'node:fs';
import http from 'node:http';
import { createInterface } from 'node:readline';

if (!fs.existsSync('/.dockerenv') || process.cwd() !== '/work') process.exit(2);
const lines = createInterface({ input: process.stdin, crlfDelay: Infinity });
const responses = lines[Symbol.asyncIterator]();
let count = 0, ready = false, stop = false, busy = false, final = false;
const server = http.createServer(async (req, res) => {
    if (stop || !ready || busy || req.method !== 'POST' || req.url !== '/v1/chat/completions' || count >= 14) {
        stop = true;
        res.writeHead(400).end();
        return;
    }
    busy = true;
    let keepalive;
    try {
        let body = '';
        req.setEncoding('utf8');
        for await (const chunk of req) {
            body += chunk;
            if (Buffer.byteLength(body) > 1048576) throw Error('request limit');
        }
        const raw = JSON.parse(body);
        // Initial prompt evaluation on hosted CPUs can outlive a local
        // HTTP idle timer. SSE comments carry no completion or tool data.
        if (raw.stream) {
            res.writeHead(200, {'Content-Type': 'text/event-stream'});
            res.write(': waiting\n\n');
            keepalive = setInterval(() => res.write(': waiting\n\n'), 10000);
        }
        count++;
        process.stdout.write('request ' + JSON.stringify(raw) + '\n');
        const {value, done} = await responses.next();
        if (done || !value.startsWith('data: ')) throw Error('reader stopped');
        const message = JSON.parse(value.slice(6));
        final = !message.tool_calls;
        const finish_reason = final ? 'stop' : 'tool_calls';
        const envelope = {id: 'r' + count, model: raw.model, created: 1};
        if (raw.stream) {
            message.tool_calls?.forEach((c, i) => c.index = i);
            for (const choice of [{index: 0, delta: message, finish_reason: null},
                                  {index: 0, delta: {}, finish_reason}]) {
                res.write('data: ' + JSON.stringify({...envelope, object: 'chat.completion.chunk',
                    choices: [choice]}) + '\n\n');
            }
            res.end('data: [DONE]\n\n');
        } else {
            res.writeHead(200, {'Content-Type': 'application/json'}).end(JSON.stringify(
                {...envelope, object: 'chat.completion', choices: [{index: 0, message, finish_reason}]}));
        }
    } catch (e) {
        stop = true;
        if (!res.headersSent) res.writeHead(400);
        res.end();
    } finally { clearInterval(keepalive); busy = false; }
});
server.listen(0, '127.0.0.1');
await once(server, 'listening');
const dir = fs.mkdtempSync('/tmp/home-');
const provider = {baseUrl: 'http://127.0.0.1:' + server.address().port + '/v1', api: 'openai-completions',
    apiKey: 'offline', compat: {supportsStore: false, supportsDeveloperRole: false},
    models: [{id: 'local', reasoning: false, contextWindow: 16384, maxTokens: 1024}]};
fs.writeFileSync(dir + '/models.json', JSON.stringify({providers: {bench: provider}}));
const child = spawn(process.execPath, ['/ref/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js',
    '--offline', '--print', '--no-session', '--no-extensions', '--no-skills', '--provider', 'bench',
    '--model', 'local', '--thinking', 'off', '--tools', 'read,edit,write,find,grep,ls,bash',
    '--extension', '/ref/gate.ts', '--', process.argv[2]],
    {stdio: ['ignore', 'pipe', 'pipe'], env: {PATH: '/usr/bin:/bin', SHELL: '/bin/bash', HOME: dir, PI_CODING_AGENT_DIR: dir}});
const err = createInterface({input: child.stderr});
err.on('line', line => {
    if (line === 'gate ready') ready = true;
    process.stderr.write(line + '\n');
});
let output = '';
child.stdout.setEncoding('utf8');
child.stdout.on('data', text => output += text);
const [code] = await once(child, 'close');
lines.close();
server.close();
process.stdin.destroy();
if (code === 0 && final && !stop && output.trim()) process.stdout.write('answer ' + JSON.stringify(output) + '\n');
else process.exitCode = 1;
