import { Coins, LogOut } from "lucide-react";
import Link from "next/link";
import { redirect } from "next/navigation";
import { Logo } from "@/components/logo";
import { SidebarNav } from "@/components/sidebar-nav";
import { isAdmin } from "@/lib/admin";
import { getUser } from "@/lib/supabase/server";
import { signOut } from "./actions";

export default async function DashboardLayout({ children }: LayoutProps<"/dashboard">) {
  const { supabase, user } = await getUser();
  if (!user) redirect("/login");
  const [{ data: profile }, admin] = await Promise.all([
    supabase.from("profiles").select("credits, plan_tier").eq("id", user.id).single(),
    isAdmin(),
  ]);

  return (
    <div className="min-h-screen md:flex">
      <aside className="border-b border-zinc-200 bg-white md:sticky md:top-0 md:flex md:h-screen md:w-60 md:shrink-0 md:flex-col md:border-r md:border-b-0">
        <div className="flex items-center justify-between px-4 py-4 md:px-5 md:py-5">
          <Link href="/dashboard"><Logo /></Link>
        </div>
        <div className="px-3 pb-3 md:flex-1">
          <SidebarNav isAdmin={admin} />
        </div>
        <div className="hidden border-t border-zinc-200 p-4 md:block">
          <Link href="/dashboard/account" className="block truncate text-sm font-medium text-zinc-900 hover:underline" title={user.email}>
            {typeof user.user_metadata?.full_name === "string" && user.user_metadata.full_name ? user.user_metadata.full_name : user.email}
          </Link>
          <p className="text-xs capitalize text-zinc-500">{profile?.plan_tier ?? "free"} plan</p>
          <form action={signOut} className="mt-3">
            <button className="inline-flex items-center gap-1.5 text-xs font-medium text-zinc-600 hover:text-zinc-900">
              <LogOut className="h-3.5 w-3.5" /> Sign out
            </button>
          </form>
        </div>
      </aside>

      <div className="min-w-0 flex-1">
        <header className="flex items-center justify-end gap-3 border-b border-zinc-200 bg-white/80 px-6 py-3 backdrop-blur">
          <Link
            href="/dashboard/usage"
            className="inline-flex items-center gap-1.5 rounded-full border border-zinc-200 bg-white px-3 py-1 text-sm font-medium text-zinc-800 hover:bg-zinc-50"
          >
            <Coins className="h-4 w-4 text-amber-500" aria-hidden />
            {profile?.credits ?? 0} credits
          </Link>
          <form action={signOut} className="md:hidden">
            <button className="text-sm text-zinc-600">Sign out</button>
          </form>
        </header>
        <main className="mx-auto max-w-6xl px-6 py-8">{children}</main>
      </div>
    </div>
  );
}
