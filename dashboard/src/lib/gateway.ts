import "server-only";
import { createClient } from "@/lib/supabase/server";
import { wakeFetch } from "@/lib/wake-fetch";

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
    return await wakeFetch(`${GATEWAY}${path}`, {
      ...init,
      cache: "no-store",
      headers: { ...(init.headers ?? {}), Authorization: `Bearer ${session.access_token}` },
    });
  } catch {
    return null;
  }
}

export type Connections = {
  google?: { email: string | null; scopes: string[] };
  github?: { login: string | null };
  razorpay?: { hint: string; mode: "test" | "live" };
  tavily?: { hint: string };
  erpnext?: { site: string; hint: string };
  odoo?: { site: string; db: string; login: string };
};

/** JSON from a gateway call made for the signed-in user, or an error message to show. */
export async function gatewayJson<T>(path: string, init: RequestInit = {}): Promise<{ data?: T; error?: string }> {
  const res = await gatewayFetch(path, {
    ...init,
    headers: { ...(init.headers ?? {}), ...(init.body ? { "Content-Type": "application/json" } : {}) },
  });
  if (!res) return { error: "Can't reach the gateway right now." };
  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    /* not JSON */
  }
  if (!res.ok) {
    const detail = (body as { detail?: unknown } | null)?.detail;
    return { error: typeof detail === "string" ? detail : `The gateway answered HTTP ${res.status}.` };
  }
  return { data: body as T };
}

export async function getConnections(): Promise<{ connections: Connections; error: string | null }> {
  const res = await gatewayFetch("/oauth/connections");
  if (!res) return { connections: {}, error: "Can't reach the gateway right now." };
  if (!res.ok) return { connections: {}, error: `The gateway answered HTTP ${res.status}.` };
  const data = (await res.json()) as { connections: Connections };
  return { connections: data.connections, error: null };
}
