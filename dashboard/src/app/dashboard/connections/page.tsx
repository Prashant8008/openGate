import { PageHeader } from "@/components/page-header";
import { getSkillCatalog } from "@/lib/skills";
import { getUser } from "@/lib/supabase/server";
import { disconnectProvider } from "../actions";

const PROVIDERS = [
  { id: "google", name: "Google", blurb: "Gmail, Calendar and Drive skills.", plannedSkills: ["Gmail", "Google Calendar"] },
  { id: "github", name: "GitHub", blurb: "Repositories, issues and pull requests.", plannedSkills: ["GitHub issues", "GitHub repos"] },
];

export default async function ConnectionsPage() {
  const { supabase, user } = await getUser();
  const [{ data: connections }, { skills }] = await Promise.all([
    supabase.from("oauth_connections").select("id, provider, updated_at").eq("user_id", user!.id),
    getSkillCatalog(),
  ]);

  return (
    <>
      <PageHeader
        title="Connections"
        description="Some skills act on your own accounts. Connect an account once here; its tokens are stored encrypted and only used by the skills you switch on."
      />
      <div className="grid gap-4 sm:grid-cols-2">
        {PROVIDERS.map((p) => {
          const connection = (connections ?? []).find((c) => c.provider === p.id);
          const needing = skills.filter((s) => s.required_oauth.includes(p.id)).map((s) => s.name);
          return (
            <article key={p.id} className="flex flex-col rounded-2xl border border-zinc-200 bg-white p-5 shadow-sm">
              <div className="flex items-center justify-between">
                <h2 className="font-semibold text-zinc-900">{p.name}</h2>
                {connection ? (
                  <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-xs font-medium text-emerald-700">Connected</span>
                ) : (
                  <span className="rounded-full bg-zinc-100 px-2 py-0.5 text-xs font-medium text-zinc-600">Coming soon</span>
                )}
              </div>
              <p className="mt-2 flex-1 text-sm text-zinc-600">{p.blurb}</p>
              <p className="mt-3 text-xs text-zinc-500">
                {needing.length > 0 ? `Used by: ${needing.join(", ")}` : `Planned skills: ${p.plannedSkills.join(", ")}`}
              </p>
              <div className="mt-4">
                {connection ? (
                  <form action={disconnectProvider}>
                    <input type="hidden" name="id" value={connection.id} />
                    <button className="rounded-lg border border-red-200 px-3 py-1.5 text-sm font-medium text-red-700 hover:bg-red-50">Disconnect</button>
                  </form>
                ) : (
                  <button disabled className="cursor-not-allowed rounded-lg border border-zinc-200 px-3 py-1.5 text-sm font-medium text-zinc-400">
                    Connect {p.name}
                  </button>
                )}
              </div>
            </article>
          );
        })}
      </div>
    </>
  );
}
