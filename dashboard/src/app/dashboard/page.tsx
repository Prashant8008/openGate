import Link from "next/link";
import { PageHeader } from "@/components/page-header";
import { SkillIcon } from "@/components/skill-icon";
import { getSkillCatalog } from "@/lib/skills";
import { getUser } from "@/lib/supabase/server";
import { SkillGrid } from "./skill-grid";

export default async function SkillsPage() {
  const { supabase, user } = await getUser();
  const [{ skills, community, comingSoon, error }, { data: rows }, { data: connections }] = await Promise.all([
    getSkillCatalog(),
    supabase.from("user_skills").select("skill_slug, is_enabled").eq("user_id", user!.id),
    supabase.from("oauth_connections").select("provider").eq("user_id", user!.id),
  ]);

  const enabled = (rows ?? []).filter((r) => r.is_enabled).map((r) => r.skill_slug as string);
  const connected = (connections ?? []).map((c) => c.provider as string);

  return (
    <>
      <PageHeader
        title="Skills"
        description="Switch on the skills your agents can use. Every AI client connected with your API key sees only the skills that are on here."
      />
      {error ? (
        <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">{error}</div>
      ) : (
        <SkillGrid skills={skills} initialEnabled={enabled} connectedProviders={connected} />
      )}
      <section className="mt-10">
        <div className="mb-3 flex flex-wrap items-end justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold text-zinc-900">Community skills</h2>
            <p className="mt-0.5 max-w-2xl text-xs text-zinc-500">
              Made and hosted by other openGate users, and reviewed before they appear here. When you use one, your tool
              inputs are sent to its creator&apos;s server. Your API key, email and connected accounts never are.
            </p>
          </div>
          <Link href="/dashboard/publish" className="text-xs font-medium text-zinc-700 underline underline-offset-2 hover:text-zinc-900">
            Publish your own skill
          </Link>
        </div>
        {community.length > 0 ? (
          <SkillGrid skills={community} initialEnabled={enabled} connectedProviders={connected} />
        ) : (
          <p className="rounded-xl border border-dashed border-zinc-300 bg-white/60 p-5 text-sm text-zinc-600">
            No community skills yet. Be the first to publish one.
          </p>
        )}
      </section>
      {comingSoon.length > 0 && (
        <section className="mt-10">
          <h2 className="mb-3 text-sm font-semibold text-zinc-900">Coming soon</h2>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {comingSoon.map((s) => (
              <div key={s.slug} className="rounded-2xl border border-dashed border-zinc-300 bg-white/60 p-5">
                <div className="flex items-center gap-3">
                  <SkillIcon icon={s.icon} category={s.category} />
                  <div>
                    <p className="text-sm font-semibold text-zinc-900">{s.name}</p>
                    <p className="text-xs capitalize text-zinc-500">{s.category}</p>
                  </div>
                </div>
                <p className="mt-3 text-sm text-zinc-600">{s.description}</p>
              </div>
            ))}
          </div>
        </section>
      )}
    </>
  );
}
