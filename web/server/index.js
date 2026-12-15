// Jarvis web server: issues OpenVidu access tokens that dispatch the `jarvis` agent
// into a fresh room, and serves the built frontend.
//
// Env: LIVEKIT_API_KEY, LIVEKIT_API_SECRET (OpenVidu credentials),
//      LIVEKIT_URL (OpenVidu as seen from inside this container),
//      LIVEKIT_PUBLIC_URL (URL the browser uses to reach OpenVidu), PORT.
import express from 'express';
import { randomBytes } from 'node:crypto';
import { existsSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { AccessToken, RoomAgentDispatch, RoomConfiguration, RoomServiceClient } from 'livekit-server-sdk';

const PORT = Number(process.env.PORT ?? 3000);
const API_KEY = process.env.LIVEKIT_API_KEY ?? 'devkey';
const API_SECRET = process.env.LIVEKIT_API_SECRET ?? 'secret';
const PUBLIC_URL = process.env.LIVEKIT_PUBLIC_URL ?? 'ws://localhost:7880';
const AGENT_NAME = process.env.JARVIS_AGENT_NAME ?? 'jarvis';

const rooms = new RoomServiceClient(
  (process.env.LIVEKIT_URL ?? 'ws://openvidu:7880').replace(/^ws/, 'http'),
  API_KEY,
  API_SECRET,
);

const app = express();
app.use(express.json());

app.post('/api/token', async (req, res) => {
  const name = String(req.body?.name ?? '').trim().slice(0, 40) || 'User';
  const language = ['en', 'es'].includes(req.body?.language) ? req.body.language : 'en';

  // A token means a new room, so the last one to ask takes over: otherwise a session
  // the page cannot see (another browser, or a tab loaded before the lock existed)
  // keeps answering the same microphone as a second Jarvis. Only rooms this server
  // names: the e2e tests use their own prefix.
  try {
    const previous = await rooms.listRooms();
    await Promise.all(
      previous
        .filter((room) => room.name.startsWith('jarvis-'))
        .map((room) => rooms.deleteRoom(room.name)),
    );
  } catch (err) {
    console.warn(`could not close the previous rooms: ${err instanceof Error ? err.message : err}`);
  }

  const roomName = `jarvis-${randomBytes(3).toString('hex')}`;
  const identity = `user-${randomBytes(3).toString('hex')}`;

  const at = new AccessToken(API_KEY, API_SECRET, { identity, name, ttl: '2h' });
  at.addGrant({
    roomJoin: true,
    room: roomName,
    canPublish: true,
    canSubscribe: true,
    canPublishData: true,
  });
  // Dispatch Jarvis into the room as soon as the user joins it, in the chosen language
  // (the agent reads it from the dispatch metadata).
  at.roomConfig = new RoomConfiguration({
    agents: [new RoomAgentDispatch({ agentName: AGENT_NAME, metadata: JSON.stringify({ language }) })],
  });

  res.json({ serverUrl: PUBLIC_URL, token: await at.toJwt(), roomName, identity, language });
});

app.get('/api/health', (_req, res) => res.json({ ok: true }));

// Production: serve the built frontend.
const dist = join(dirname(fileURLToPath(import.meta.url)), '..', 'dist');
if (existsSync(dist)) {
  app.use(express.static(dist));
  app.get(/^\/(?!api\/).*/, (_req, res) => res.sendFile(join(dist, 'index.html')));
}

app.listen(PORT, () => console.log(`Jarvis web on http://localhost:${PORT} (OpenVidu: ${PUBLIC_URL})`));
