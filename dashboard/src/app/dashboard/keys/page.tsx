import { KeyRound } from "lucide-react";
import { CopyButton } from "@/components/copy-button";
import { PageHeader } from "@/components/page-header";
import { getUser } from "@/lib/supabase/server";
import { revokeApiKey } from "../actions";
import { CreateKey } from "./create-key";

const dateFmt = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeStyle: "short" });

export default async function KeysPage() {
  const { supabase, user } = await getUser();
  const { data: keys } = await supabase
    .from("api_keys")
    .select("id, key_prefix, is_active, created_at")
    .eq("user_id", user!.id)
    .order("created_at", { ascending: false });

  const mcpUrl = process.env.NEXT_PUBLIC_MCP_URL ?? "http://localhost:8080/mcp";
  const claudeCode = `claude mcp add --transport http opengate ${mcpUrl} --header "Authorization: Bearer YOUR_KEY"`;
  const active = (keys ?? []).filter((k) => k.is_active);
  const revoked = (keys ?? []).filter((k) => !k.is_active);

  return (
    <>
      <PageHeader
        title="API keys"
        description="Each key lets an AI client call your skills and spend your credits. Keep keys secret; revoke any key you no longer use."
      >
        <CreateKey />
      </PageHeader>

      <section className="mb-8 rounded-2xl border border-zinc-200 bg-white p-5 shadow-sm">
        <h2 className="text-sm font-semibold text-zinc-900">Connect an AI client</h2>
        <p className="mt-1 text-sm text-zinc-600">
          Add a remote MCP server (HTTP) with this URL, and send your key in the <code className="font-mono text-xs">Authorization</code> header.
        </p>
        <dl className="mt-4 grid gap-3 text-sm sm:grid-cols-[8rem_1fr]">
          <dt className="text-zinc-500">MCP URL</dt>
          <dd className="flex flex-wrap items-center gap-2">
            <code className="rounded bg-zinc-100 px-2 py-1 font-mono text-xs">{mcpUrl}</code>
            <CopyButton value={mcpUrl} />
          </dd>
          <dt className="text-zinc-500">Header</dt>
          <dd><code className="rounded bg-zinc-100 px-2 py-1 font-mono text-xs">Authorization: Bearer sk_live_…</code></dd>
          <dt className="text-zinc-500">Claude Code</dt>
          <dd className="flex min-w-0 flex-wrap items-center gap-2">
            <code className="block min-w-0 max-w-full overflow-x-auto whitespace-nowrap rounded bg-zinc-100 px-2 py-1 font-mono text-xs">{claudeCode}</code>
            <CopyButton value={claudeCode} />
          </dd>
        </dl>
      </section>

      <section className="overflow-hidden rounded-2xl border border-zinc-200 bg-white shadow-sm">
        <div className="border-b border-zinc-100 px-5 py-3">
          <h2 className="text-sm font-semibold text-zinc-900">Your keys</h2>
        </div>
        {active.length === 0 && revoked.length === 0 ? (
          <div className="flex flex-col items-center gap-2 px-5 py-12 text-center">
            <KeyRound className="h-6 w-6 text-zinc-400" aria-hidden />
            <p className="text-sm text-zinc-600">No keys yet. Create one to connect your first AI client.</p>
          </div>
        ) : (
          <ul className="divide-y divide-zinc-100">
            {[...active, ...revoked].map((key) => (
              <li key={key.id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-3">
                <div className="flex items-center gap-3">
                  <code className={`font-mono text-sm ${key.is_active ? "text-zinc-900" : "text-zinc-400 line-through"}`}>
                    {key.key_prefix}…
                  </code>
                  <span
                    className={`rounded-full px-2 py-0.5 text-xs font-medium ${
                      key.is_active ? "bg-emerald-50 text-emerald-700" : "bg-zinc-100 text-zinc-500"
                    }`}
                  >
                    {key.is_active ? "Active" : "Revoked"}
                  </span>
                </div>
                <div className="flex items-center gap-4">
                  <span className="text-xs text-zinc-500">Created {dateFmt.format(new Date(key.created_at))}</span>
                  {key.is_active && (
                    <form action={revokeApiKey}>
                      <input type="hidden" name="id" value={key.id} />
                      <button className="rounded-md border border-red-200 px-2.5 py-1 text-xs font-medium text-red-700 hover:bg-red-50">
                        Revoke
                      </button>
                    </form>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}
