/** Whether a server was looked at after something ended. Both times come from Fleet's clock, never from this device. */
export const newer = (looked: string | null, ended: string | null) => !!looked && !!ended && Date.parse(looked) > Date.parse(ended);

/** Asks until the answer is yes. False when it takes too long, or when nobody needs the answer any more. */
export async function until(ask: () => Promise<boolean>, needed: () => boolean, most = 30_000, every = 700): Promise<boolean> {
  const end = Date.now() + most;
  while (needed() && Date.now() < end) {
    try { if (await ask()) return true; } catch { /* the next question may work */ }
    await new Promise((r) => setTimeout(r, every));
  }
  return false;
}
