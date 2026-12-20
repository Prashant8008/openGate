"use server";

import { revalidatePath } from "next/cache";
import { requireAdmin } from "@/lib/admin";
import { gatewayFetch, gatewayJson } from "@/lib/gateway";

const SLUG = /^[a-z][a-z0-9_]{1,63}$/;
const ICON = /^[a-z0-9-]{1,40}$/;

export type ActionResult = { error?: string; ok?: string };

/** Add (positive) or remove (negative) credits. Checked again in the RPC. */
export async function adjustCredits(_: ActionResult, formData: FormData): Promise<ActionResult> {
  const { supabase } = await requireAdmin();
  const userId = String(formData.get("user_id") ?? "");
  const amount = Number(formData.get("amount"));
  if (!Number.isInteger(amount) || amount === 0 || Math.abs(amount) > 1_000_000) return { error: "Enter a whole number." };
  const { data, error } = await supabase.rpc("admin_adjust_credits", { p_user_id: userId, p_amount: amount });
  if (error) return { error: error.message };
  revalidatePath("/dashboard/admin/users");
  return { ok: `Balance is now ${data}.` };
}

function text(formData: FormData, key: string, max: number): string | null {
  const value = String(formData.get(key) ?? "").trim();
  return value ? value.slice(0, max) : null;
}

function readOverride(formData: FormData): { row?: Record<string, unknown>; error?: string } {
  const slug = String(formData.get("slug") ?? "");
  if (!SLUG.test(slug)) return { error: "Slug must be lowercase letters, digits and _ (2-64 chars, starting with a letter)." };
  const icon = text(formData, "icon", 40);
  if (icon && !ICON.test(icon)) return { error: "Icon must be lowercase letters, digits and -." };
  const costRaw = String(formData.get("credit_cost") ?? "").trim();
  const cost = costRaw === "" ? null : Number(costRaw);
  if (cost !== null && (!Number.isInteger(cost) || cost < 0 || cost > 10_000)) return { error: "Credit cost must be 0-10000." };
  return {
    row: {
      slug,
      name: text(formData, "name", 120),
      description: text(formData, "description", 2000),
      category: text(formData, "category", 60)?.toLowerCase() ?? null,
      icon,
      credit_cost: cost,
      is_enabled: formData.get("is_enabled") === "on",
    },
  };
}

/** Tell the gateway to re-read skill_settings now instead of within 30 s. */
async function refreshGateway() {
  await gatewayFetch("/admin/catalog/refresh", { method: "POST" });
}

/** Save overrides for a skill that exists in code. Empty fields fall back to skill.yaml. */
export async function saveSkillOverride(_: ActionResult, formData: FormData): Promise<ActionResult> {
  const { supabase, user } = await requireAdmin();
  const { row, error } = readOverride(formData);
  if (!row) return { error };
  const { error: dbError } = await supabase
    .from("skill_settings")
    .upsert({ ...row, is_planned: false, updated_by: user.id }, { onConflict: "slug" });
  if (dbError) return { error: dbError.message };
  await refreshGateway();
  revalidatePath("/dashboard", "layout");
  return { ok: "Saved. Users see the change within a few seconds." };
}

/** Add a catalog entry for a skill that has no code yet ("coming soon"). */
export async function addPlannedSkill(_: ActionResult, formData: FormData): Promise<ActionResult> {
  const { supabase, user } = await requireAdmin();
  const { row, error } = readOverride(formData);
  if (!row) return { error };
  if (!row.name || !row.description || !row.category) return { error: "Name, category and description are required." };
  const { error: dbError } = await supabase
    .from("skill_settings")
    .insert({ ...row, is_enabled: true, is_planned: true, updated_by: user.id });
  if (dbError) return { error: dbError.code === "23505" ? "A skill with that slug already exists." : dbError.message };
  await refreshGateway();
  revalidatePath("/dashboard", "layout");
  return { ok: `Added "${row.name}" as coming soon.` };
}

/** Delete the override row: the skill goes back to its skill.yaml values (or a planned entry disappears). */
export async function resetSkill(formData: FormData) {
  const { supabase } = await requireAdmin();
  const slug = String(formData.get("slug") ?? "");
  if (!SLUG.test(slug)) return;
  await supabase.from("skill_settings").delete().eq("slug", slug);
  await refreshGateway();
  revalidatePath("/dashboard", "layout");
}

/** Approve, reject or turn off a community skill. The gateway re-checks is_admin and reloads at once. */
export async function reviewCommunitySkill(_: ActionResult, formData: FormData): Promise<ActionResult> {
  await requireAdmin();
  const slug = String(formData.get("slug") ?? "");
  const status = String(formData.get("status") ?? "");
  if (!SLUG.test(slug) || !["approved", "rejected", "disabled", "pending"].includes(status)) return { error: "Invalid request." };
  const note = String(formData.get("note") ?? "").trim().slice(0, 1000);
  const { error } = await gatewayJson(`/admin/hub/${slug}/review`, {
    method: "POST",
    body: JSON.stringify({ status, note: note || null }),
  });
  if (error) return { error };
  revalidatePath("/dashboard", "layout");
  return { ok: status === "approved" ? "Approved: it is live for everyone now." : `Saved as ${status}.` };
}
