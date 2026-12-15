// One live session per browser. Every /api/token call creates a room and dispatches
// its own Jarvis, and two of them share the same microphone and speakers: both hear
// each other and answer over the other. A web lock is held for the lifetime of the
// session and the browser drops it when the tab closes or crashes, so a session that
// ends badly never blocks the next one.

const SESSION_LOCK = 'jarvis-session';

export type SessionLock = { release: () => void };

export async function acquireSessionLock(): Promise<SessionLock | null> {
  if (!navigator.locks) return { release: () => {} };

  let releaseLock = () => {};
  const held = new Promise<void>((resolve) => {
    releaseLock = resolve;
  });
  let report: (acquired: boolean) => void = () => {};
  const decided = new Promise<boolean>((resolve) => {
    report = resolve;
  });

  void navigator.locks.request(SESSION_LOCK, { ifAvailable: true }, async (lock) => {
    report(lock !== null);
    if (lock) await held;
  });

  return (await decided) ? { release: releaseLock } : null;
}
