import Link from "next/link";
import { PageHeader } from "@/components/page-header";
import { SkillIcon } from "@/components/skill-icon";
import { getConnections, gatewayJson } from "@/lib/gateway";
import { PublishForm, type Repo } from "./publish-form";
import { SkillActions } from "./skill-actions";
import { StatusBadge } from "./status-badge";

export type CommunityRow = {
  slug: string;
  owner_login: string | null;
  name: string;
  category: string;
  description: string;
  icon: string;
  credit_cost: number;
  timeout_seconds: number;
  endpoint_url: string;
  repo_full_name: string;
  repo_url: string | null;
  commit_sha: string | null;
  tools: { name: string; description: string; input_schema: Record<string, unknown> }[];
  status: string;
  review_note: string | null;
  updated_at: string;
};

export default async function PublishPage() {
  const { connections } = await getConnections();
  const github = connections.github;
  const [repos, mine] = github
    ? await Promise.all([
        gatewayJson<{ repos: Repo[] }>("/hub/repos"),
        gatewayJson<{ skills: CommunityRow[] }>("/hub/mine"),
      ])
    : [null, null];

  return (
    <>
      <PageHeader
        title="Publish a skill"
        description="Share your own skill with every openGate user. You host it as a small MCP server; openGate lists it, forwards calls to it and handles keys and credits."
      />

      {!github ? (
        <div className="rounded-2xl border border-zinc-200 bg-white p-5 text-sm text-zinc-700 shadow-sm">
          <p className="font-medium text-zinc-900">Connect GitHub first</p>
          <p className="mt-1">Skills are published from a GitHub repository you own, so openGate can check it&apos;s yours.</p>
          <Link href="/dashboard/connections" className="mt-3 inline-block rounded-lg bg-zinc-900 px-3.5 py-2 text-sm font-medium text-white hover:bg-zinc-800">
            Go to Connections
          </Link>
        </div>
      ) : (
        <div className="grid gap-6 lg:grid-cols-2">
          <section className="rounded-2xl border border-zinc-200 bg-white p-5 shadow-sm">
            <p className="mb-3 text-sm text-zinc-600">
              Publishing as <span className="font-medium text-zinc-900">@{github.login}</span>
            </p>
            {repos?.error && <p className="mb-3 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900">{repos.error}</p>}
            <PublishForm repos={repos?.data?.repos ?? []} />
          </section>
          <section className="space-y-2 text-sm text-zinc-600">
            <p className="font-medium text-zinc-900">How it works</p>
            <ol className="list-decimal space-y-1.5 pl-5">
              <li>Build an MCP server (Streamable HTTP) with your tools and host it on any https URL, for example Render or Cloudflare.</li>
              <li>
                Add <code>opengate.yaml</code> to the root of your public repo with the skill&apos;s name, price and server URL.
              </li>
              <li>Publish the repo here. openGate reads the file, lists your tools and gives you a secret (once).</li>
              <li>
                Set the secret as <code>OPENGATE_SECRET</code> on your server. An admin reviews the skill, then everyone can switch it on.
              </li>
            </ol>
            <p>
              Full guide and a ready-to-copy example:{" "}
              <a
                href="https://github.com/Prashant8008/openGate/blob/main/docs/community-skills.md"
                target="_blank"
                rel="noopener noreferrer"
                className="font-medium text-zinc-900 underline"
              >
                docs/community-skills.md
              </a>
            </p>
          </section>
        </div>
      )}

      {github && (
        <section className="mt-8">
          <h2 className="mb-3 text-sm font-semibold text-zinc-900">Your skills</h2>
          {mine?.error && <p className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900">{mine.error}</p>}
          {mine?.data && mine.data.skills.length === 0 && <p className="text-sm text-zinc-500">You haven&apos;t published a skill yet.</p>}
          <div className="space-y-3">
            {mine?.data?.skills.map((s) => (
              <article key={s.slug} className="rounded-2xl border border-zinc-200 bg-white p-5 shadow-sm">
                <div className="flex flex-wrap items-start gap-3">
                  <SkillIcon icon={s.icon} category={s.category} />
                  <div className="min-w-0 flex-1">
                    <p className="font-semibold text-zinc-900">
                      {s.name} <code className="ml-1 text-xs font-normal text-zinc-400">{s.slug}</code>
                    </p>
                    <p className="text-xs text-zinc-500">
                      <a href={s.repo_url ?? "#"} target="_blank" rel="noopener noreferrer" className="underline">
                        {s.repo_full_name}
                      </a>{" "}
                      @ {s.commit_sha?.slice(0, 7)} · {s.credit_cost} credit{s.credit_cost === 1 ? "" : "s"}/call · {s.tools.length} tool
                      {s.tools.length === 1 ? "" : "s"}
                    </p>
                  </div>
                  <StatusBadge status={s.status} />
                </div>
                {s.review_note && (
                  <p className="mt-3 rounded-lg bg-zinc-50 px-3 py-2 text-sm text-zinc-700">
                    <span className="font-medium">Reviewer note:</span> {s.review_note}
                  </p>
                )}
                <p className="mt-3 text-xs text-zinc-500">
                  Tools users see: {s.tools.map((t) => `${s.slug}__${t.name}`).join(", ")}
                </p>
                <div className="mt-4">
                  <SkillActions slug={s.slug} />
                </div>
              </article>
            ))}
          </div>
        </section>
      )}
    </>
  );
}
