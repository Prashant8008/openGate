import { PageHeader } from "@/components/page-header";
import { requireAdmin } from "@/lib/admin";
import { gatewayFetch } from "@/lib/gateway";
import type { Skill } from "@/lib/skills";
import { Panel, SetupNotice } from "../ui";
import { AddSkillForm, PlannedRow, SkillEditor, type Override } from "./editors";

type CatalogSkill = Skill & { enabled: boolean; yaml: Skill };
type Catalog = { skills: CatalogSkill[]; load_errors: Record<string, string> };

export default async function AdminSkills() {
  const { supabase } = await requireAdmin();
  const [res, { data: rows, error }] = await Promise.all([
    gatewayFetch("/admin/catalog"),
    supabase.from("skill_settings").select("*").order("slug"),
  ]);

  let catalog: Catalog | null = null;
  let gatewayError: string | null = null;
  if (!res) gatewayError = "Can't reach the gateway. Is it running, and is GATEWAY_URL set?";
  else if (!res.ok) gatewayError = `The gateway answered HTTP ${res.status}${res.status === 403 ? " (it doesn't see you as an admin yet)" : ""}.`;
  else catalog = (await res.json()) as Catalog;

  if (error) {
    return (
      <>
        <PageHeader title="Skills catalog" />
        <SetupNotice message={error.message} />
      </>
    );
  }

  const overrides = new Map((rows as Override[]).map((r) => [r.slug, r]));
  const codeSlugs = new Set(catalog?.skills.map((s) => s.slug) ?? []);
  const planned = (rows as Override[]).filter((r) => !codeSlugs.has(r.slug));

  return (
    <>
      <PageHeader
        title="Skills catalog"
        description="Edit how each skill appears to users, change its price, or switch it off for everyone. Blank fields use the value from the skill's skill.yaml."
      />

      {gatewayError && <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">{gatewayError}</div>}

      {catalog && Object.keys(catalog.load_errors).length > 0 && (
        <div className="mb-4 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-900">
          <p className="font-medium">Some skill folders failed to load on the gateway:</p>
          <ul className="mt-1 list-disc pl-5">
            {Object.entries(catalog.load_errors).map(([folder, msg]) => (
              <li key={folder}><code>{folder}</code>: {msg}</li>
            ))}
          </ul>
        </div>
      )}

      {catalog && (
        <div className="space-y-3">
          {catalog.skills.map((s) => (
            <SkillEditor key={s.slug} skill={s} yaml={s.yaml} enabled={s.enabled} override={overrides.get(s.slug) ?? null} />
          ))}
        </div>
      )}

      <Panel title="Add a new skill">
        <div className="grid gap-6 p-5 lg:grid-cols-2">
          <AddSkillForm />
          <div className="space-y-2 text-sm text-zinc-600">
            <p className="font-medium text-zinc-900">How a new skill goes live</p>
            <ol className="list-decimal space-y-1.5 pl-5">
              <li>Add it here first. Users see it as <em>Coming soon</em> on their Skills page.</li>
              <li>
                Build it in the repo: a folder <code>skills/&lt;slug&gt;/</code> with <code>skill.yaml</code> and{" "}
                <code>handler.py</code> (copy <code>skills/pdf_reader</code> as a template). The folder name must equal the slug.
              </li>
              <li>Push to GitHub. The host redeploys the gateway, and the skill becomes live automatically.</li>
              <li>Anything you typed here keeps overriding the skill.yaml values until you press Reset.</li>
            </ol>
            <p className="pt-1 text-xs text-zinc-500">
              Skills run code on the server, so they can&apos;t be created from this page alone. This keeps uploads of
              untrusted code out of the gateway.
            </p>
          </div>
        </div>
      </Panel>

      {planned.length > 0 && (
        <Panel title="Coming soon (no code yet)">
          <ul className="divide-y divide-zinc-100">
            {planned.map((p) => (
              <PlannedRow key={p.slug} row={p} />
            ))}
          </ul>
        </Panel>
      )}
    </>
  );
}
