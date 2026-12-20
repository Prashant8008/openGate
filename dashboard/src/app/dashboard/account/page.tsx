import { Coins, LogOut } from "lucide-react";
import Link from "next/link";
import { PageHeader } from "@/components/page-header";
import { getUser } from "@/lib/supabase/server";
import { signOut } from "../actions";
import { NameForm, PasswordForm } from "./forms";

const dateFmt = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium" });
const dateTimeFmt = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeStyle: "short" });

const PROVIDER_LABELS: Record<string, string> = { email: "Email and password", google: "Google", github: "GitHub" };

function Card({ title, description, children }: { title: string; description?: string; children: React.ReactNode }) {
  return (
    <section className="rounded-2xl border border-zinc-200 bg-white p-5 shadow-sm">
      <h2 className="text-sm font-semibold text-zinc-900">{title}</h2>
      {description && <p className="mt-1 text-sm text-zinc-600">{description}</p>}
      <div className="mt-4">{children}</div>
    </section>
  );
}

function Stat({ label, value, href }: { label: string; value: number | string; href: string }) {
  return (
    <Link href={href} className="rounded-xl border border-zinc-200 bg-zinc-50 px-4 py-3 hover:bg-zinc-100">
      <p className="text-xl font-semibold tabular-nums text-zinc-900">{value}</p>
      <p className="text-xs text-zinc-500">{label}</p>
    </Link>
  );
}

export default async function AccountPage() {
  const { supabase, user } = await getUser();
  const since = daysAgo(30);
  const [{ data: profile }, keys, skills, { data: connections }, published, calls] = await Promise.all([
    supabase.from("profiles").select("credits, plan_tier, created_at").eq("id", user!.id).single(),
    supabase.from("api_keys").select("id", { count: "exact", head: true }).eq("user_id", user!.id).eq("is_active", true),
    supabase.from("user_skills").select("skill_slug", { count: "exact", head: true }).eq("user_id", user!.id).eq("is_enabled", true),
    supabase.from("oauth_connections").select("provider").eq("user_id", user!.id),
    supabase.from("community_skills").select("slug", { count: "exact", head: true }).eq("owner_id", user!.id),
    supabase.from("execution_logs").select("id", { count: "exact", head: true }).eq("user_id", user!.id).gte("created_at", since),
  ]);

  const name = typeof user!.user_metadata?.full_name === "string" ? user!.user_metadata.full_name : "";
  const email = user!.email ?? "";
  const initials = (name || email).trim().slice(0, 1).toUpperCase() || "?";
  const providers: string[] = (user!.app_metadata?.providers as string[] | undefined) ?? [user!.app_metadata?.provider ?? "email"];
  const hasPassword = providers.includes("email");
  const connected = new Set((connections ?? []).map((c) => c.provider as string));

  return (
    <>
      <PageHeader title="Account" description="Your profile, sign-in and plan." />

      <div className="mb-6 flex flex-wrap items-center gap-4 rounded-2xl border border-zinc-200 bg-white p-5 shadow-sm">
        <span className="flex h-14 w-14 items-center justify-center rounded-full bg-zinc-900 text-xl font-semibold text-white" aria-hidden>
          {initials}
        </span>
        <div className="min-w-0 flex-1">
          <p className="truncate text-lg font-semibold text-zinc-900">{name || email}</p>
          {name && <p className="truncate text-sm text-zinc-600">{email}</p>}
          <p className="mt-0.5 text-xs text-zinc-500">
            Member since {dateFmt.format(new Date(profile?.created_at ?? user!.created_at))}
            {user!.last_sign_in_at && ` · Last sign-in ${dateTimeFmt.format(new Date(user!.last_sign_in_at))}`}
          </p>
        </div>
        <form action={signOut}>
          <button className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-300 px-3 py-2 text-sm font-medium text-zinc-700 hover:bg-zinc-100">
            <LogOut className="h-4 w-4" aria-hidden /> Sign out
          </button>
        </form>
      </div>

      <div className="mb-6 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
        <Stat label="Skills switched on" value={skills.count ?? 0} href="/dashboard" />
        <Stat label="Active API keys" value={keys.count ?? 0} href="/dashboard/keys" />
        <Stat label="Tool calls, last 30 days" value={calls.count ?? 0} href="/dashboard/usage" />
        <Stat label="Connected accounts" value={connected.size} href="/dashboard/connections" />
        <Stat label="Skills you published" value={published.count ?? 0} href="/dashboard/publish" />
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Profile" description="Shown on your dashboard. Your email is your sign-in and can't be changed here.">
          <NameForm name={name} />
        </Card>

        <Card title="Plan and credits">
          <div className="flex items-center gap-4">
            <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-amber-50 text-amber-600">
              <Coins className="h-5 w-5" aria-hidden />
            </span>
            <div>
              <p className="text-2xl font-semibold tabular-nums text-zinc-900">{profile?.credits ?? 0} credits</p>
              <p className="text-sm capitalize text-zinc-500">{profile?.plan_tier ?? "free"} plan</p>
            </div>
          </div>
          <div className="mt-4 flex gap-4 text-sm">
            <Link href="/dashboard/billing" className="font-medium text-zinc-800 underline underline-offset-2">Top up credits</Link>
            <Link href="/dashboard/usage" className="font-medium text-zinc-800 underline underline-offset-2">See usage</Link>
          </div>
        </Card>

        <Card title="Sign-in" description={`You sign in with ${providers.map((p) => PROVIDER_LABELS[p] ?? p).join(" and ")}.`}>
          {hasPassword ? (
            <PasswordForm />
          ) : (
            <p className="text-sm text-zinc-600">This account has no password, so there is nothing to change here.</p>
          )}
        </Card>

        <Card title="Connected accounts" description="Accounts your skills can use. Tokens stay encrypted and are never shown to your AI.">
          <ul className="divide-y divide-zinc-100 text-sm">
            {[
              { id: "google", label: "Google", use: "Calendar and Gmail drafts" },
              { id: "github", label: "GitHub", use: "Publishing community skills" },
            ].map((p) => (
              <li key={p.id} className="flex items-center justify-between gap-3 py-2.5">
                <div>
                  <p className="font-medium text-zinc-900">{p.label}</p>
                  <p className="text-xs text-zinc-500">{p.use}</p>
                </div>
                <span
                  className={`rounded-full px-2 py-0.5 text-xs font-medium ${
                    connected.has(p.id) ? "bg-emerald-50 text-emerald-700" : "bg-zinc-100 text-zinc-500"
                  }`}
                >
                  {connected.has(p.id) ? "Connected" : "Not connected"}
                </span>
              </li>
            ))}
          </ul>
          <Link href="/dashboard/connections" className="mt-3 inline-block text-sm font-medium text-zinc-800 underline underline-offset-2">
            Manage connections
          </Link>
        </Card>
      </div>
    </>
  );
}

function daysAgo(days: number) {
  return new Date(Date.now() - days * 24 * 3600 * 1000).toISOString();
}
