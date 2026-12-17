import "server-only";
import { createClient } from "@/lib/supabase/server";

const GATEWAY = process.env.GATEWAY_URL ?? "http://127.0.0.1:8080";

/** Server-to-server call to the gateway on behalf of the signed-in user.
 *  The gateway verifies the Supabase access token itself. */
export async function gatewayFetch(path: string, init: RequestInit = {}): Promise<Response | null> {
  const supabase = await createClient();
  const {
    data: { session },
  } = await supabase.auth.getSession();
  if (!session) return null;
  try {
    return await fetch(`${GATEWAY}${path}`, {
      ...init,
      cache: "no-store",
      signal: AbortSignal.timeout(10_000),
      headers: { ...(init.headers ?? {}), Authorization: `Bearer ${session.access_token}` },
    });
  } catch {
    return null;
  }
}

export type Connections = { google?: { email: string | null; scopes: string[] } };

export async function getConnections(): Promise<{ connections: Connections; error: string | null }> {
  const res = await gatewayFetch("/oauth/connections");
  if (!res) return { connections: {}, error: "Can't reach the gateway right now." };
  if (!res.ok) return { connections: {}, error: `The gateway answered HTTP ${res.status}.` };
  const data = (await res.json()) as { connections: Connections };
  return { connections: data.connections, error: null };
}
