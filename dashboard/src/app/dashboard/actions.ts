"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { gatewayFetch } from "@/lib/gateway";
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

export async function signOut() {
  const { supabase } = await requireUser();
  await supabase.auth.signOut();
  redirect("/login");
}
