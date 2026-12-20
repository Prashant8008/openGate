import "server-only";
import { notFound, redirect } from "next/navigation";
import { getUser } from "@/lib/supabase/server";

/** The signed-in user if they are an admin; otherwise a 404 (the admin area
 *  doesn't reveal that it exists). Admin data is still protected by RLS and the
 *  admin_* RPCs in schema.sql, which check is_admin() themselves. */
export async function requireAdmin() {
  const { supabase, user } = await getUser();
  if (!user) redirect("/login");
  const { data } = await supabase.from("profiles").select("is_admin").eq("id", user.id).single();
  if (!data?.is_admin) notFound();
  return { supabase, user };
}

export async function isAdmin(): Promise<boolean> {
  const { supabase, user } = await getUser();
  if (!user) return false;
  const { data } = await supabase.from("profiles").select("is_admin").eq("id", user.id).single();
  return Boolean(data?.is_admin);
}
