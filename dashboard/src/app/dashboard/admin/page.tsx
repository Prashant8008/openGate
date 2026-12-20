import Link from "next/link";
import { PageHeader } from "@/components/page-header";
import { requireAdmin } from "@/lib/admin";
import { getSkillCatalog } from "@/lib/skills";
import { Panel, SetupNotice, Stat, dateTimeFmt } from "./ui";

type Daily = { day: string; signups: number; requests: number; errors: number };
type Stats = {
  days: number;
  users_total: number;
  users_new: number;
  users_active: number;
  keys_active: number;
  requests: number;
  requests_failed: number;
  tool_calls: number;
  credits_used: number;
  avg_ms: number;
  daily: Daily[];
  by_method: { method: string; count: number }[];
  by_skill: { skill: string; calls: number; errors: number; avg_ms: number; credits: number }[];
  recent_errors: {
    created_at: string;
    rpc_method: string | null;
    tool_name: string | null;
    skill_slug: string | null;
    http_status: number;
    outcome: string;
    error: string | null;
    email: string | null;
  }[];
};

const RANGES = [7, 14, 30, 90];

export default async function AdminOverview({ searchParams }: PageProps<"/dashboard/admin">) {
  const { supabase } = await requireAdmin();
  const params = await searchParams;
  const days = RANGES.includes(Number(params.days)) ? Number(params.days) : 14;

  const [{ data, error }, { skills }] = await Promise.all([
    supabase.rpc("admin_stats", { p_days: days }),
    getSkillCatalog(),
  ]);
  const names = new Map(skills.map((s) => [s.slug, s.name]));

  const range = (
    <div className="flex gap-1">
      {RANGES.map((d) => (
        <Link
          key={d}
          href={`/dashboard/admin?days=${d}`}
          className={`rounded-full px-3 py-1 text-sm font-medium ${
            d === days ? "bg-zinc-900 text-white" : "border border-zinc-200 bg-white text-zinc-700 hover:bg-zinc-50"
          }`}
        >
          {d}d
        </Link>
      ))}
    </div>
  );

  if (error || !data) {
    return (
      <>
        <PageHeader title="Admin overview" />
        <SetupNotice message={error?.message ?? "No data returned."} />
      </>
    );
  }
  const s = data as Stats;
  const failRate = s.requests ? Math.round((s.requests_failed / s.requests) * 100) : 0;

  return (
    <>
      <PageHeader title="Admin overview" description={`Users and MCP traffic for the last ${s.days} days.`}>
        {range}
      </PageHeader>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="Users (all time)" value={s.users_total} hint={`${s.users_new} new in ${s.days}d · ${s.keys_active} active keys`} />
        <Stat label={`Active users (${s.days}d)`} value={s.users_active} hint="Made at least one MCP request" />
        <Stat label={`MCP requests (${s.days}d)`} value={s.requests} hint={`${s.tool_calls} tool calls · avg ${s.avg_ms} ms`} />
        <Stat label="Failed requests" value={`${failRate}%`} hint={`${s.requests_failed} failed · ${s.credits_used} credits used`} />
      </div>

      <Panel title="Requests per day">
        <BarChart
          rows={s.daily.map((d) => ({ label: d.day, value: d.requests, part: d.errors }))}
          legend={[
            { cls: "bg-zinc-900", label: "Requests" },
            { cls: "bg-red-500", label: "Failed" },
          ]}
        />
      </Panel>

      <Panel title="Sign-ups per day">
        <BarChart rows={s.daily.map((d) => ({ label: d.day, value: d.signups, part: 0 }))} legend={[{ cls: "bg-zinc-900", label: "New users" }]} />
      </Panel>

      <div className="grid gap-x-6 lg:grid-cols-3">
        <div className="lg:col-span-2">
          <Panel title="Traffic by skill">
            {s.by_skill.length === 0 ? (
              <Empty text="No tool calls in this period." />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="bg-zinc-50 text-left text-xs text-zinc-500">
                    <tr>
                      <th className="px-5 py-2 font-medium">Skill</th>
                      <th className="px-5 py-2 text-right font-medium">Calls</th>
                      <th className="px-5 py-2 text-right font-medium">Errors</th>
                      <th className="px-5 py-2 text-right font-medium">Avg time</th>
                      <th className="px-5 py-2 text-right font-medium">Credits</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-zinc-100">
                    {s.by_skill.map((r) => (
                      <tr key={r.skill}>
                        <td className="px-5 py-2.5 text-zinc-900">{names.get(r.skill) ?? r.skill}</td>
                        <td className="px-5 py-2.5 text-right tabular-nums">{r.calls}</td>
                        <td className={`px-5 py-2.5 text-right tabular-nums ${r.errors ? "text-red-600" : "text-zinc-500"}`}>{r.errors}</td>
                        <td className="px-5 py-2.5 text-right tabular-nums text-zinc-600">{r.avg_ms} ms</td>
                        <td className="px-5 py-2.5 text-right tabular-nums">{r.credits}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>
        </div>
        <Panel title="Requests by MCP method">
          {s.by_method.length === 0 ? (
            <Empty text="No requests yet." />
          ) : (
            <ul className="divide-y divide-zinc-100 text-sm">
              {s.by_method.map((m) => (
                <li key={m.method} className="flex justify-between px-5 py-2.5">
                  <code className="text-zinc-800">{m.method}</code>
                  <span className="tabular-nums text-zinc-600">{m.count}</span>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>

      <Panel title="Latest failed requests">
        {s.recent_errors.length === 0 ? (
          <Empty text="No failures. Nice." />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-zinc-50 text-left text-xs text-zinc-500">
                <tr>
                  <th className="px-5 py-2 font-medium">Time</th>
                  <th className="px-5 py-2 font-medium">User</th>
                  <th className="px-5 py-2 font-medium">Request</th>
                  <th className="px-5 py-2 font-medium">Result</th>
                  <th className="px-5 py-2 font-medium">Detail</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-100">
                {s.recent_errors.map((e, i) => (
                  <tr key={i}>
                    <td className="whitespace-nowrap px-5 py-2.5 text-zinc-600">{dateTimeFmt.format(new Date(e.created_at))}</td>
                    <td className="px-5 py-2.5 text-zinc-800">{e.email ?? <span className="text-zinc-400">unknown key</span>}</td>
                    <td className="px-5 py-2.5"><code className="text-xs">{e.tool_name ?? e.rpc_method ?? "—"}</code></td>
                    <td className="px-5 py-2.5">
                      <span className="rounded-full bg-red-50 px-2 py-0.5 text-xs font-medium text-red-700">
                        {e.outcome} · {e.http_status}
                      </span>
                    </td>
                    <td className="max-w-xs truncate px-5 py-2.5 text-xs text-zinc-500" title={e.error ?? ""}>{e.error ?? ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </>
  );
}

function BarChart({
  rows,
  legend,
}: {
  rows: { label: string; value: number; part: number }[];
  legend: { cls: string; label: string }[];
}) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  const total = rows.reduce((sum, r) => sum + r.value, 0);
  return (
    <div className="px-5 py-4">
      <div className="mb-3 flex items-center gap-4 text-xs text-zinc-500">
        {legend.map((l) => (
          <span key={l.label} className="inline-flex items-center gap-1.5">
            <span className={`h-2 w-2 rounded-sm ${l.cls}`} /> {l.label}
          </span>
        ))}
        <span className="ml-auto tabular-nums">Peak {max === 1 && total === 0 ? 0 : max} / day</span>
      </div>
      <div className="flex h-36 items-end gap-1">
        {rows.map((r) => (
          <div
            key={r.label}
            className="group relative flex h-full flex-1 flex-col justify-end"
            title={`${r.label}: ${r.value}${r.part ? ` (${r.part} failed)` : ""}`}
          >
            <div className="flex flex-col justify-end overflow-hidden rounded-t bg-zinc-900" style={{ height: `${(r.value / max) * 100}%` }}>
              {r.part > 0 && <div className="bg-red-500" style={{ height: `${(r.part / Math.max(r.value, 1)) * 100}%` }} />}
            </div>
          </div>
        ))}
      </div>
      <div className="mt-1 flex justify-between text-[11px] text-zinc-400">
        <span>{rows[0]?.label.slice(5)}</span>
        <span>{rows[rows.length - 1]?.label.slice(5)}</span>
      </div>
    </div>
  );
}

function Empty({ text }: { text: string }) {
  return <p className="px-5 py-8 text-center text-sm text-zinc-500">{text}</p>;
}
