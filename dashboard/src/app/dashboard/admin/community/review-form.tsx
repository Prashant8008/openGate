"use client";

import { useActionState } from "react";
import { reviewCommunitySkill, type ActionResult } from "../actions";

const ACTIONS = [
  { status: "approved", label: "Approve", style: "bg-emerald-600 text-white hover:bg-emerald-700" },
  { status: "rejected", label: "Reject", style: "border border-red-200 text-red-700 hover:bg-red-50" },
  { status: "disabled", label: "Turn off", style: "border border-zinc-200 text-zinc-700 hover:bg-zinc-50" },
];

export function ReviewForm({ slug, status, note }: { slug: string; status: string; note: string | null }) {
  const [state, action, pending] = useActionState<ActionResult, FormData>(reviewCommunitySkill, {});
  return (
    <form action={action} className="space-y-2">
      <input type="hidden" name="slug" value={slug} />
      <textarea
        name="note"
        defaultValue={note ?? ""}
        rows={2}
        maxLength={1000}
        placeholder="Note to the creator (shown on their Publish page). Say what to fix when rejecting."
        className="w-full rounded-md border border-zinc-300 px-2.5 py-1.5 text-sm focus:border-zinc-500 focus:outline-none"
      />
      <div className="flex flex-wrap items-center gap-2">
        {ACTIONS.filter((a) => a.status !== status).map((a) => (
          <button
            key={a.status}
            name="status"
            value={a.status}
            disabled={pending}
            className={`rounded-lg px-3 py-1.5 text-xs font-medium disabled:opacity-50 ${a.style}`}
          >
            {a.label}
          </button>
        ))}
        {state.error && <span className="text-xs text-red-600">{state.error}</span>}
        {state.ok && <span className="text-xs text-emerald-700">{state.ok}</span>}
      </div>
    </form>
  );
}
