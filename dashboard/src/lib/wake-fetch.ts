import "server-only";

/** fetch() for the gateway that rides out a cold start.
 *  On Render's free plan the gateway sleeps when idle; while it wakes (up to about a
 *  minute) requests time out or get a 502/503/504 from Render's proxy. Retry those
 *  until `budgetMs` runs out, then return the last response (or throw the last error). */
export async function wakeFetch(url: string, init: RequestInit = {}, budgetMs = 60_000): Promise<Response> {
  const deadline = Date.now() + budgetMs;
  for (;;) {
    const left = deadline - Date.now();
    try {
      const res = await fetch(url, { ...init, signal: AbortSignal.timeout(Math.max(1_000, Math.min(20_000, left))) });
      if (![502, 503, 504].includes(res.status) || deadline - Date.now() < 3_000) return res;
    } catch (err) {
      if (deadline - Date.now() < 3_000) throw err;
    }
    await new Promise((r) => setTimeout(r, 3_000));
  }
}
