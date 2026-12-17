import { PageHeader } from "@/components/page-header";
import { getSkillCatalog } from "@/lib/skills";
import { getUser } from "@/lib/supabase/server";
import { SkillGrid } from "./skill-grid";

export default async function SkillsPage() {
  const { supabase, user } = await getUser();
  const [{ skills, error }, { data: rows }, { data: connections }] = await Promise.all([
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
    </>
  );
}
