"use client";

import { useActionState } from "react";
import { adjustCredits, type ActionResult } from "../actions";

export function CreditsForm({ userId }: { userId: string }) {
  const [state, action, pending] = useActionState<ActionResult, FormData>(adjustCredits, {});
  return (
    <form action={action} className="flex items-center gap-2">
      <input type="hidden" name="user_id" value={userId} />
      <input
        name="amount"
        type="number"
        step={1}
        placeholder="+100"
        aria-label="Credits to add (negative to remove)"
        className="w-20 rounded-md border border-zinc-300 px-2 py-1 text-sm tabular-nums"
        required
      />
      <button disabled={pending} className="rounded-md bg-zinc-900 px-2.5 py-1 text-xs font-medium text-white disabled:opacity-50">
        {pending ? "…" : "Apply"}
      </button>
      {state.error && <span className="text-xs text-red-600">{state.error}</span>}
      {state.ok && <span className="text-xs text-emerald-700">{state.ok}</span>}
    </form>
  );
}
