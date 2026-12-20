import { PageHeader } from "@/components/page-header";
import { SkillIcon } from "@/components/skill-icon";
import { requireAdmin } from "@/lib/admin";
import { gatewayJson } from "@/lib/gateway";
import type { CommunityRow } from "../../publish/page";
import { StatusBadge } from "../../publish/status-badge";
import { Panel, dateTimeFmt } from "../ui";
import { ReviewForm } from "./review-form";

const ORDER = ["pending", "approved", "rejected", "disabled"];

export default async function AdminCommunity() {
  await requireAdmin();
  const { data, error } = await gatewayJson<{ skills: CommunityRow[] }>("/admin/hub");
  const skills = (data?.skills ?? []).sort(
    (a, b) => ORDER.indexOf(a.status) - ORDER.indexOf(b.status) || b.updated_at.localeCompare(a.updated_at),
  );
  const pending = skills.filter((s) => s.status === "pending").length;

  return (
    <>
      <PageHeader
        title="Community skills"
        description="Skills users published from GitHub. Each runs on its creator's own server; openGate only forwards calls. Check what each tool says it does before approving: AI clients read these descriptions."
      />
      {error && <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">{error}</div>}
      {data && skills.length === 0 && <p className="text-sm text-zinc-500">Nobody has published a skill yet.</p>}
      {pending > 0 && <p className="mb-3 text-sm font-medium text-amber-800">{pending} waiting for review</p>}

      <div className="space-y-4">
        {skills.map((s) => (
          <Panel
            key={s.slug}
            title={`${s.name} (${s.slug})`}
            right={<StatusBadge status={s.status} />}
          >
            <div className="grid gap-5 p-5 lg:grid-cols-[1fr_320px]">
              <div className="min-w-0 space-y-3 text-sm">
                <div className="flex items-start gap-3">
                  <SkillIcon icon={s.icon} category={s.category} />
                  <p className="text-zinc-700">{s.description}</p>
                </div>
                <dl className="grid grid-cols-[110px_1fr] gap-x-3 gap-y-1 text-xs">
                  <dt className="text-zinc-500">Creator</dt>
                  <dd>
                    <a href={`https://github.com/${s.owner_login}`} target="_blank" rel="noopener noreferrer" className="underline">
                      @{s.owner_login}
                    </a>
                  </dd>
                  <dt className="text-zinc-500">Repository</dt>
                  <dd>
                    <a href={s.repo_url ?? "#"} target="_blank" rel="noopener noreferrer" className="underline">
                      {s.repo_full_name}
                    </a>{" "}
                    at <code>{s.commit_sha?.slice(0, 7)}</code>
                  </dd>
                  <dt className="text-zinc-500">Server</dt>
                  <dd className="break-all font-mono">{s.endpoint_url}</dd>
                  <dt className="text-zinc-500">Price, timeout</dt>
                  <dd>
                    {s.credit_cost} credits/call, {s.timeout_seconds}s · category {s.category}
                  </dd>
                  <dt className="text-zinc-500">Updated</dt>
                  <dd>{dateTimeFmt.format(new Date(s.updated_at))}</dd>
                </dl>
                <div>
                  <p className="mb-1 text-xs font-medium text-zinc-700">Tools ({s.tools.length}), exactly as users&apos; AI clients will see them</p>
                  <ul className="space-y-2">
                    {s.tools.map((t) => (
                      <li key={t.name} className="rounded-lg bg-zinc-50 p-3">
                        <code className="text-xs font-semibold text-zinc-900">
                          {s.slug}__{t.name}
                        </code>
                        <p className="mt-1 whitespace-pre-wrap text-xs text-zinc-700">{t.description}</p>
                        <details className="mt-1">
                          <summary className="cursor-pointer text-[11px] text-zinc-500">Input schema</summary>
                          <pre className="mt-1 max-h-60 overflow-auto rounded bg-white p-2 text-[11px] text-zinc-700">
                            {JSON.stringify(t.input_schema, null, 2)}
                          </pre>
                        </details>
                      </li>
                    ))}
                  </ul>
                </div>
              </div>
              <div className="space-y-2">
                <ReviewForm slug={s.slug} status={s.status} note={s.review_note} />
                <p className="text-[11px] leading-relaxed text-zinc-500">
                  Approving shows the skill to every user. If the creator publishes changes, it comes back here as waiting for review.
                  You can turn it off at any time.
                </p>
              </div>
            </div>
          </Panel>
        ))}
      </div>
    </>
  );
}
