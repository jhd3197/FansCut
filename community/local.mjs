// The community service on this computer, for trying it out and for the tests. It needs
// Node 22.13 or newer and nothing else:
//
//   node community/local.mjs [--port 6470] [--db cuts.sqlite]
//
// Then set `community.share_url: http://127.0.0.1:6470` in FansCut's config.yaml.
import { readFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { DatabaseSync } from 'node:sqlite';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { parseArgs } from 'node:util';
import worker from './worker.js';

// The few calls of Cloudflare's D1 that worker.js makes, on Node's own SQLite.
export function database(path = ':memory:') {
  const db = new DatabaseSync(path);
  db.exec(readFileSync(fileURLToPath(new URL('schema.sql', import.meta.url)), 'utf8'));
  return {
    prepare: (sql) => {
      const make = (args) => ({
        bind: (...next) => make(next),
        first: async () => db.prepare(sql).get(...args) ?? null,
        all: async () => ({ results: db.prepare(sql).all(...args) }),
        run: async () => db.prepare(sql).run(...args),
      });
      return make([]);
    },
  };
}

export function serve({ port = 0, env }) {
  const server = createServer(async (req, res) => {
    const url = `http://${req.headers.host}${req.url}`;
    const headers = { ...req.headers, 'cf-connecting-ip': req.socket.remoteAddress };
    const body = ['GET', 'HEAD'].includes(req.method) ? undefined : req;
    const answer = await worker.fetch(new Request(url, { method: req.method, headers, body, duplex: 'half' }), env);
    res.writeHead(answer.status, Object.fromEntries(answer.headers));
    res.end(req.method === 'HEAD' ? undefined : Buffer.from(await answer.arrayBuffer()));
  });
  return new Promise((ok) => { server.listen(port, '127.0.0.1', () => ok(server)); });
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const { values } = parseArgs({ options: { port: { type: 'string', default: '6470' }, db: { type: 'string', default: ':memory:' } } });
  const server = await serve({ port: Number(values.port), env: { DB: database(values.db), REVIEW: process.env.REVIEW, ADMIN_KEY: process.env.ADMIN_KEY } });
  console.log(`http://127.0.0.1:${server.address().port}`);
}
