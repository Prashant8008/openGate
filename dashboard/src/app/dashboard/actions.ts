"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { gatewayFetch, gatewayJson } from "@/lib/gateway";
import { getUser } from "@/lib/supabase/server";

async function requireUser() {
  const { supabase, user } = await getUser();
  if (!user) redirect("/login");
  return { supabase, user };
}

/** Turn a skill on or off for the signed-in user (RLS: own rows only). */
export async function setSkillEnabled(slug: string, enabled: boolean): Promise<{ error?: string }> {
  if (!/^[a-z][a-z0-9_]{1,63}$/.test(slug)) return { error: "Unknown skill." };
  const { supabase, user } = await requireUser();
  const { error } = await supabase
    .from("user_skills")
    .upsert({ user_id: user.id, skill_slug: slug, is_enabled: enabled }, { onConflict: "user_id,skill_slug" });
  if (error) return { error: "Could not save. Try again." };
  revalidatePath("/dashboard");
  return {};
}

/** Mint a key via the create_api_key RPC. The plaintext comes back once, here. */
export async function createApiKey(): Promise<{ key?: string; error?: string }> {
  const { supabase } = await requireUser();
  const { data, error } = await supabase.rpc("create_api_key");
  if (error || typeof data !== "string") return { error: "Could not create a key. Try again." };
  revalidatePath("/dashboard/keys");
  return { key: data };
}

export async function revokeApiKey(formData: FormData) {
  const id = String(formData.get("id") ?? "");
  const { supabase, user } = await requireUser();
  await supabase.from("api_keys").update({ is_active: false }).eq("id", id).eq("user_id", user.id);
  revalidatePath("/dashboard/keys");
}

/** Ask the gateway for a Google consent URL and send the browser there. */
export async function connectGoogle() {
  await requireUser();
  const res = await gatewayFetch("/oauth/google/start", { method: "POST" });
  if (!res?.ok) redirect("/dashboard/connections?google=unavailable");
  const { url } = (await res.json()) as { url: string };
  redirect(url);
}

/** Revoke at Google and delete the stored tokens (done by the gateway). */
export async function disconnectGoogle() {
  await requireUser();
  const res = await gatewayFetch("/oauth/google/disconnect", { method: "POST" });
  revalidatePath("/dashboard", "layout");
  redirect(`/dashboard/connections?google=${res?.ok ? "disconnected" : "error"}`);
}

/** Ask the gateway for a GitHub consent URL (used to publish community skills). */
export async function connectGitHub() {
  await requireUser();
  const res = await gatewayFetch("/oauth/github/start", { method: "POST" });
  if (!res?.ok) redirect("/dashboard/connections?github=unavailable");
  const { url } = (await res.json()) as { url: string };
  redirect(url);
}

export async function disconnectGitHub() {
  await requireUser();
  const res = await gatewayFetch("/oauth/github/disconnect", { method: "POST" });
  revalidatePath("/dashboard", "layout");
  redirect(`/dashboard/connections?github=${res?.ok ? "disconnected" : "error"}`);
}

/** Save the user's own Razorpay keys (checked and stored encrypted by the gateway). */
export async function saveRazorpayKeys(_prev: { error?: string; ok?: boolean }, formData: FormData): Promise<{ error?: string; ok?: boolean }> {
  await requireUser();
  const { error } = await gatewayJson("/credentials/razorpay", {
    method: "POST",
    body: JSON.stringify({
      key_id: String(formData.get("key_id") ?? "").trim(),
      key_secret: String(formData.get("key_secret") ?? "").trim(),
    }),
  });
  if (error) return { error };
  revalidatePath("/dashboard", "layout");
  return { ok: true };
}

export async function removeRazorpayKeys() {
  await requireUser();
  const res = await gatewayFetch("/credentials/razorpay/disconnect", { method: "POST" });
  revalidatePath("/dashboard", "layout");
  redirect(`/dashboard/connections?razorpay=${res?.ok ? "removed" : "error"}`);
}

/** Save the user's own Tavily API key for the Web Search skill (checked and stored encrypted by the gateway). */
export async function saveTavilyKey(_prev: { error?: string; ok?: boolean }, formData: FormData): Promise<{ error?: string; ok?: boolean }> {
  await requireUser();
  const { error } = await gatewayJson("/credentials/tavily", {
    method: "POST",
    body: JSON.stringify({ api_key: String(formData.get("api_key") ?? "").trim() }),
  });
  if (error) return { error };
  revalidatePath("/dashboard", "layout");
  return { ok: true };
}

export async function removeTavilyKey() {
  await requireUser();
  const res = await gatewayFetch("/credentials/tavily/disconnect", { method: "POST" });
  revalidatePath("/dashboard", "layout");
  redirect(`/dashboard/connections?tavily=${res?.ok ? "removed" : "error"}`);
}

type FormResult = { error?: string; ok?: boolean };

async function saveBusinessApp(provider: "erpnext" | "odoo", fields: string[], formData: FormData): Promise<FormResult> {
  await requireUser();
  const body = Object.fromEntries(fields.map((f) => [f, String(formData.get(f) ?? "").trim()]));
  const { error } = await gatewayJson(`/credentials/${provider}`, { method: "POST", body: JSON.stringify(body) });
  if (error) return { error };
  revalidatePath("/dashboard", "layout");
  return { ok: true };
}

async function removeBusinessApp(provider: "erpnext" | "odoo") {
  await requireUser();
  const res = await gatewayFetch(`/credentials/${provider}/disconnect`, { method: "POST" });
  revalidatePath("/dashboard", "layout");
  redirect(`/dashboard/connections?${provider}=${res?.ok ? "removed" : "error"}`);
}

/** Save the user's ERPNext site address + API key/secret (the gateway signs in once to check, then stores them encrypted). */
export async function saveErpnext(_prev: FormResult, formData: FormData): Promise<FormResult> {
  return saveBusinessApp("erpnext", ["url", "api_key", "api_secret"], formData);
}

export async function removeErpnext() {
  await removeBusinessApp("erpnext");
}

/** Save the user's Odoo address, database, login and API key (checked by logging in once, stored encrypted). */
export async function saveOdoo(_prev: FormResult, formData: FormData): Promise<FormResult> {
  return saveBusinessApp("odoo", ["url", "db", "username", "api_key"], formData);
}

export async function removeOdoo() {
  await removeBusinessApp("odoo");
}

export type CheckoutOrder = { order_id: string; amount: number; currency: string; key_id: string; credits: number; description: string };

/** Create a Razorpay order for a credit pack. The gateway decides the price. */
export async function createCreditOrder(pack: string): Promise<{ order?: CheckoutOrder; email?: string; error?: string }> {
  const { user } = await requireUser();
  const { data, error } = await gatewayJson<CheckoutOrder>("/billing/order", { method: "POST", body: JSON.stringify({ pack }) });
  if (error || !data) return { error: error ?? "Could not start the payment." };
  return { order: data, email: user.email ?? undefined };
}

/** Send Razorpay's success response to the gateway, which checks it and adds the credits. */
export async function verifyCreditPayment(payload: {
  razorpay_order_id: string;
  razorpay_payment_id: string;
  razorpay_signature: string;
}): Promise<{ credits?: number; error?: string }> {
  await requireUser();
  const { data, error } = await gatewayJson<{ applied: boolean; credits: number }>("/billing/verify", {
    method: "POST",
    body: JSON.stringify({
      order_id: payload.razorpay_order_id,
      payment_id: payload.razorpay_payment_id,
      signature: payload.razorpay_signature,
    }),
  });
  if (error || !data) return { error: error ?? "Could not confirm the payment." };
  revalidatePath("/dashboard", "layout");
  return { credits: data.credits };
}

export async function signOut() {
  const { supabase } = await requireUser();
  await supabase.auth.signOut();
  redirect("/login");
}
