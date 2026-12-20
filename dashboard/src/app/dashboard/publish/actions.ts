"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { gatewayJson } from "@/lib/gateway";
import { getUser } from "@/lib/supabase/server";

export type PublishResult = { error?: string; ok?: string; secret?: string | null };

const SLUG = /^[a-z][a-z0-9_]{1,63}$/;

async function requireUser() {
  const { user } = await getUser();
  if (!user) redirect("/login");
}

/** The gateway checks repo ownership, reads opengate.yaml, lists the server's tools and saves it for review. */
export async function publishSkill(_: PublishResult, formData: FormData): Promise<PublishResult> {
  await requireUser();
  const repo = String(formData.get("repo") ?? "").trim();
  if (!repo) return { error: "Pick a repository." };
  const { data, error } = await gatewayJson<{ skill: { name: string; status: string }; secret: string | null; unchanged: boolean }>(
    "/hub/publish",
    { method: "POST", body: JSON.stringify({ repo }) },
  );
  if (!data) return { error };
  revalidatePath("/dashboard/publish");
  const ok = data.unchanged
    ? `Nothing changed in "${data.skill.name}", so it keeps its status (${data.skill.status}).`
    : `"${data.skill.name}" was sent for review. It appears in the community list once an admin approves it.`;
  return { ok, secret: data.secret };
}

export async function rotateSecret(slug: string): Promise<{ secret?: string; error?: string }> {
  await requireUser();
  if (!SLUG.test(slug)) return { error: "Unknown skill." };
  const { data, error } = await gatewayJson<{ secret: string }>(`/hub/skills/${slug}/secret`, { method: "POST" });
  return data ? { secret: data.secret } : { error };
}

export async function deleteSkill(formData: FormData) {
  await requireUser();
  const slug = String(formData.get("slug") ?? "");
  if (!SLUG.test(slug)) return;
  await gatewayJson(`/hub/skills/${slug}`, { method: "DELETE" });
  revalidatePath("/dashboard", "layout");
}
