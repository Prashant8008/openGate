"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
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

export async function disconnectProvider(formData: FormData) {
  const id = String(formData.get("id") ?? "");
  const { supabase, user } = await requireUser();
  await supabase.from("oauth_connections").delete().eq("id", id).eq("user_id", user.id);
  revalidatePath("/dashboard/connections");
}

export async function signOut() {
  const { supabase } = await requireUser();
  await supabase.auth.signOut();
  redirect("/login");
}
