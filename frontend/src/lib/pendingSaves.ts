const pending = new Set<Promise<unknown>>();

/** Register an in-flight save so `flushPendingSaves` can wait for it. */
export function track<T>(p: Promise<T>): Promise<T> {
  pending.add(p);
  const done = () => {
    pending.delete(p);
  };
  p.then(done, done);
  return p;
}

/** Wait for every in-flight tracked save; their rejections are ignored. */
export async function flushPendingSaves(): Promise<void> {
  while (pending.size > 0) {
    await Promise.allSettled([...pending]);
  }
}
