"use client";

import { useState, useTransition } from "react";
import { deleteSkill, rotateSecret } from "./actions";
import { SecretDialog } from "./secret-dialog";

export function SkillActions({ slug }: { slug: string }) {
  const [pending, startTransition] = useTransition();
  const [secret, setSecret] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  return (
    <div className="flex flex-wrap items-center gap-2">
      <button
        type="button"
        disabled={pending}
        onClick={() => {
          if (!confirm("Make a new secret? The old one stops working at once, so update OPENGATE_SECRET on your server right after.")) return;
          startTransition(async () => {
            setError(null);
            const r = await rotateSecret(slug);
            if (r.secret) setSecret(r.secret);
            else setError(r.error ?? "Could not make a new secret.");
          });
        }}
        className="rounded-lg border border-zinc-200 px-3 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50 disabled:opacity-60"
      >
        New secret
      </button>
      <form
        action={deleteSkill}
        onSubmit={(e) => {
          if (!confirm("Remove this skill from openGate? Users who turned it on lose it at once.")) e.preventDefault();
        }}
      >
        <input type="hidden" name="slug" value={slug} />
        <button className="rounded-lg border border-red-200 px-3 py-1.5 text-xs font-medium text-red-700 hover:bg-red-50">Remove</button>
      </form>
      {error && <span className="text-xs text-red-600">{error}</span>}
      {secret && <SecretDialog secret={secret} onClose={() => setSecret(null)} />}
    </div>
  );
}
