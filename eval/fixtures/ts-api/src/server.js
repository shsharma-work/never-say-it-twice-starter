import { createServer } from 'node:http';
import { config } from './config.js';
import { getUser } from './users/service.js';

const server = createServer(async (req, res) => {
  const m = req.url && req.url.match(/^\/v1\/users\/([^/]+)$/);
  if (req.method === 'GET' && m) {
    try {
      const user = await getUser(m[1]);
      res.writeHead(200, { 'content-type': 'application/json' }).end(JSON.stringify(user));
    } catch {
      res.writeHead(404).end();
    }
    return;
  }
  res.writeHead(404).end();
});

server.listen(config.port, () => process.stdout.write(`ledgerline-api on :${config.port}\n`));
