"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { getUser } from "@/lib/supabase/server";

export type FormState = { error?: string; message?: string };

async function requireUser() {
  const { supabase, user } = await getUser();
  if (!user) redirect("/login");
  return { supabase, user };
}

/** Display name lives in Supabase Auth user metadata, so no schema change is needed. */
export async function updateName(_prev: FormState, formData: FormData): Promise<FormState> {
  const name = String(formData.get("name") ?? "").trim();
  if (name.length > 80) return { error: "Use 80 characters or fewer." };
  const { supabase } = await requireUser();
  const { error } = await supabase.auth.updateUser({ data: { full_name: name || null } });
  if (error) return { error: "Could not save your name. Try again." };
  revalidatePath("/dashboard", "layout");
  return { message: name ? "Name saved." : "Name removed." };
}

/** Checks the current password first, so an open session alone can't change it. */
export async function changePassword(_prev: FormState, formData: FormData): Promise<FormState> {
  const current = String(formData.get("current") ?? "");
  const next = String(formData.get("next") ?? "");
  const confirm = String(formData.get("confirm") ?? "");
  if (!current || !next) return { error: "Fill in every field." };
  if (next.length < 8) return { error: "Use a new password of at least 8 characters." };
  if (next !== confirm) return { error: "The new passwords don't match." };
  if (next === current) return { error: "Pick a password that's different from your current one." };

  const { supabase, user } = await requireUser();
  if (!user.email) return { error: "This account has no email password to change." };
  const { error: signInError } = await supabase.auth.signInWithPassword({ email: user.email, password: current });
  if (signInError) return { error: "Your current password is wrong." };
  const { error } = await supabase.auth.updateUser({ password: next });
  if (error) return { error: error.message || "Could not change your password. Try again." };
  return { message: "Password changed." };
}
