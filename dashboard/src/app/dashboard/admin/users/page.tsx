import { PageHeader } from "@/components/page-header";
import { requireAdmin } from "@/lib/admin";
import { Panel, SetupNotice, dateFmt, dateTimeFmt } from "../ui";
import { CreditsForm } from "./credits-form";

type AdminUser = {
  id: string;
  email: string | null;
  credits: number;
  plan_tier: string;
  is_admin: boolean;
  created_at: string;
  active_keys: number;
  skills_on: number;
  requests_30d: number;
  last_seen: string | null;
};

export default async function AdminUsers() {
  const { supabase } = await requireAdmin();
  const { data, error } = await supabase.rpc("admin_users", { p_limit: 500 });
  if (error || !data) {
    return (
      <>
        <PageHeader title="Users" />
        <SetupNotice message={error?.message ?? "No data returned."} />
      </>
    );
  }
  const users = data as AdminUser[];

  return (
    <>
      <PageHeader title="Users" description={`${users.length} account${users.length === 1 ? "" : "s"}, newest first. Use the credits box to top up testers.`} />
      <Panel title="All users">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-zinc-50 text-left text-xs text-zinc-500">
              <tr>
                <th className="px-5 py-2 font-medium">Email</th>
                <th className="px-5 py-2 font-medium">Joined</th>
                <th className="px-5 py-2 font-medium">Last request</th>
                <th className="px-5 py-2 text-right font-medium">Requests 30d</th>
                <th className="px-5 py-2 text-right font-medium">Skills on</th>
                <th className="px-5 py-2 text-right font-medium">Keys</th>
                <th className="px-5 py-2 text-right font-medium">Credits</th>
                <th className="px-5 py-2 font-medium">Add / remove credits</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-100">
              {users.map((u) => (
                <tr key={u.id}>
                  <td className="px-5 py-2.5 text-zinc-900">
                    {u.email ?? "—"}
                    {u.is_admin && <span className="ml-2 rounded-full bg-zinc-900 px-2 py-0.5 text-[10px] font-medium text-white">admin</span>}
                    <span className="ml-2 text-xs capitalize text-zinc-400">{u.plan_tier}</span>
                  </td>
                  <td className="whitespace-nowrap px-5 py-2.5 text-zinc-600">{dateFmt.format(new Date(u.created_at))}</td>
                  <td className="whitespace-nowrap px-5 py-2.5 text-zinc-600">{u.last_seen ? dateTimeFmt.format(new Date(u.last_seen)) : "never"}</td>
                  <td className="px-5 py-2.5 text-right tabular-nums">{u.requests_30d}</td>
                  <td className="px-5 py-2.5 text-right tabular-nums">{u.skills_on}</td>
                  <td className="px-5 py-2.5 text-right tabular-nums">{u.active_keys}</td>
                  <td className="px-5 py-2.5 text-right font-medium tabular-nums">{u.credits}</td>
                  <td className="px-5 py-2.5"><CreditsForm userId={u.id} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
    </>
  );
}
