import { Activity } from "lucide-react";
import Link from "next/link";
import { PageHeader } from "@/components/page-header";
import { SkillIcon } from "@/components/skill-icon";
import { getSkillCatalog } from "@/lib/skills";
import { getUser } from "@/lib/supabase/server";

const dateFmt = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeStyle: "short" });

const STATUS: Record<string, { label: string; cls: string }> = {
  success: { label: "Success", cls: "bg-emerald-50 text-emerald-700" },
  error: { label: "Error", cls: "bg-red-50 text-red-700" },
  timeout: { label: "Timed out", cls: "bg-orange-50 text-orange-700" },
  insufficient_credits: { label: "No credits", cls: "bg-amber-50 text-amber-800" },
};

export default async function UsagePage() {
  const { supabase, user } = await getUser();
  const since = daysAgoIso(30);
  const [{ data: profile }, { data: logs }, { skills }] = await Promise.all([
    supabase.from("profiles").select("credits, plan_tier").eq("id", user!.id).single(),
    supabase
      .from("execution_logs")
      .select("id, skill_slug, credits_used, status, created_at")
      .eq("user_id", user!.id)
      .gte("created_at", since)
      .order("created_at", { ascending: false })
      .limit(500),
    getSkillCatalog(),
  ]);

  const rows = logs ?? [];
  const bySlug = new Map(skills.map((s) => [s.slug, s]));
  const calls = rows.length;
  const used = rows.reduce((sum, r) => sum + r.credits_used, 0);
  const ok = rows.filter((r) => r.status === "success").length;

  const perSkill = new Map<string, { calls: number; credits: number }>();
  for (const r of rows) {
    const entry = perSkill.get(r.skill_slug) ?? { calls: 0, credits: 0 };
    entry.calls += 1;
    entry.credits += r.credits_used;
    perSkill.set(r.skill_slug, entry);
  }
  const ranked = [...perSkill.entries()].sort((a, b) => b[1].calls - a[1].calls);
  const maxCalls = ranked[0]?.[1].calls ?? 1;

  return (
    <>
      <PageHeader title="Usage" description="Your credit balance and every tool call from the last 30 days. Failed calls are never charged." />

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="Credits left" value={profile?.credits ?? 0} hint={<Link href="/dashboard/billing" className="underline underline-offset-2">Buy more</Link>} />
        <Stat label="Calls (30 days)" value={calls} />
        <Stat label="Credits used (30 days)" value={used} />
        <Stat label="Success rate" value={calls ? `${Math.round((ok / calls) * 100)}%` : "—"} />
      </div>

      {ranked.length > 0 && (
        <section className="mt-6 rounded-2xl border border-zinc-200 bg-white p-5 shadow-sm">
          <h2 className="mb-4 text-sm font-semibold text-zinc-900">Calls by skill</h2>
          <ul className="space-y-3">
            {ranked.map(([slug, s]) => {
              const skill = bySlug.get(slug);
              return (
                <li key={slug} className="flex items-center gap-3">
                  <SkillIcon icon={skill?.icon ?? "puzzle"} category={skill?.category ?? ""} size="sm" />
                  <span className="w-36 shrink-0 truncate text-sm text-zinc-800">{skill?.name ?? slug}</span>
                  <div className="h-2 flex-1 rounded-full bg-zinc-100">
                    <div className="h-2 rounded-full bg-zinc-900" style={{ width: `${(s.calls / maxCalls) * 100}%` }} />
                  </div>
                  <span className="w-28 shrink-0 text-right text-xs tabular-nums text-zinc-600">
                    {s.calls} call{s.calls === 1 ? "" : "s"} · {s.credits} cr
                  </span>
                </li>
              );
            })}
          </ul>
        </section>
      )}

      <section className="mt-6 overflow-hidden rounded-2xl border border-zinc-200 bg-white shadow-sm">
        <div className="border-b border-zinc-100 px-5 py-3">
          <h2 className="text-sm font-semibold text-zinc-900">Recent calls</h2>
        </div>
        {rows.length === 0 ? (
          <div className="flex flex-col items-center gap-2 px-5 py-12 text-center">
            <Activity className="h-6 w-6 text-zinc-400" aria-hidden />
            <p className="text-sm text-zinc-600">No calls yet. Connect an AI client with your API key to get started.</p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-zinc-50 text-left text-xs text-zinc-500">
                <tr>
                  <th className="px-5 py-2 font-medium">Time</th>
                  <th className="px-5 py-2 font-medium">Skill</th>
                  <th className="px-5 py-2 font-medium">Status</th>
                  <th className="px-5 py-2 text-right font-medium">Credits</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-100">
                {rows.slice(0, 100).map((r) => {
                  const st = STATUS[r.status] ?? { label: r.status, cls: "bg-zinc-100 text-zinc-600" };
                  return (
                    <tr key={r.id}>
                      <td className="whitespace-nowrap px-5 py-2.5 text-zinc-600">{dateFmt.format(new Date(r.created_at))}</td>
                      <td className="px-5 py-2.5 text-zinc-900">{bySlug.get(r.skill_slug)?.name ?? r.skill_slug}</td>
                      <td className="px-5 py-2.5"><span className={`rounded-full px-2 py-0.5 text-xs font-medium ${st.cls}`}>{st.label}</span></td>
                      <td className="px-5 py-2.5 text-right tabular-nums text-zinc-900">{r.credits_used}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}

function Stat({ label, value, hint }: { label: string; value: React.ReactNode; hint?: React.ReactNode }) {
  return (
    <div className="rounded-2xl border border-zinc-200 bg-white p-5 shadow-sm">
      <p className="text-xs font-medium text-zinc-500">{label}</p>
      <p className="mt-1 text-2xl font-semibold tabular-nums text-zinc-900">{value}</p>
      {hint && <p className="mt-1 text-xs text-zinc-500">{hint}</p>}
    </div>
  );
}

function daysAgoIso(days: number) {
  return new Date(Date.now() - days * 24 * 3600 * 1000).toISOString();
}
