"use client";

import { useActionState, useState } from "react";
import { publishSkill, type PublishResult } from "./actions";
import { SecretDialog } from "./secret-dialog";

export type Repo = { full_name: string; description: string; html_url: string };

export function PublishForm({ repos }: { repos: Repo[] }) {
  const [state, action, pending] = useActionState<PublishResult, FormData>(publishSkill, {});
  const [dismissed, setDismissed] = useState<string | null>(null);
  const secret = state.secret && state.secret !== dismissed ? state.secret : null;

  return (
    <form action={action} className="space-y-3">
      <label className="block">
        <span className="text-xs font-medium text-zinc-700">Repository</span>
        <input
          name="repo"
          list="opengate-repos"
          placeholder="owner/repo"
          required
          className="mt-1 w-full rounded-md border border-zinc-300 px-2.5 py-1.5 text-sm focus:border-zinc-500 focus:outline-none"
        />
        <datalist id="opengate-repos">
          {repos.map((r) => (
            <option key={r.full_name} value={r.full_name}>
              {r.description}
            </option>
          ))}
        </datalist>
        <span className="mt-0.5 block text-[11px] text-zinc-400">
          A public repo of yours with <code>opengate.yaml</code> in its root. Publishing again updates the skill.
        </span>
      </label>
      <div className="flex items-center gap-3">
        <button disabled={pending} className="rounded-lg bg-zinc-900 px-3.5 py-2 text-sm font-medium text-white hover:bg-zinc-800 disabled:opacity-60">
          {pending ? "Checking your repo and server…" : "Publish"}
        </button>
      </div>
      {state.error && <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{state.error}</p>}
      {state.ok && <p className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-800">{state.ok}</p>}
      {secret && <SecretDialog secret={secret} onClose={() => setDismissed(secret)} />}
    </form>
  );
}
