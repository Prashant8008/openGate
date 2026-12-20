import "server-only";

/** fetch() for the gateway that rides out a cold start.
 *  On Render's free plan the gateway sleeps when idle. The first request after that
 *  can get a quick 502 from Render's proxy, and the next one is held open until the
 *  instance is up (30-60 s). Aborting a held request early can stop the wake-up, so
 *  each attempt may use the whole remaining budget; only quick 502/503/504 answers
 *  and connection errors are retried. */
export async function wakeFetch(url: string, init: RequestInit = {}, budgetMs = 90_000): Promise<Response> {
  const deadline = Date.now() + budgetMs;
  for (;;) {
    const left = deadline - Date.now();
    try {
      const res = await fetch(url, { ...init, signal: AbortSignal.timeout(Math.max(1_000, left)) });
      if (![502, 503, 504].includes(res.status) || deadline - Date.now() < 3_000) return res;
    } catch (err) {
      if (deadline - Date.now() < 3_000) throw err;
    }
    await new Promise((r) => setTimeout(r, 2_000));
  }
}
