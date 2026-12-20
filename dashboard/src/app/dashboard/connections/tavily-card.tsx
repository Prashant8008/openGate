"use client";

import { CircleCheck, Search, ShieldCheck } from "lucide-react";
import { useActionState, useState } from "react";
import { removeTavilyKey, saveTavilyKey } from "../actions";

type Saved = { hint: string } | undefined;

export function TavilyCard({ saved, usedBy }: { saved: Saved; usedBy: string[] }) {
  const [state, formAction, pending] = useActionState(saveTavilyKey, {});
  const [editing, setEditing] = useState(!saved);
  const showForm = editing && !state.ok;

  return (
    <article className="flex flex-col rounded-2xl border border-zinc-200 bg-white p-5 shadow-sm">
      <div className="flex items-center justify-between">
        <h2 className="flex items-center gap-2 font-semibold text-zinc-900">
          <Search className="h-4 w-4 text-sky-700" aria-hidden /> Tavily (web search)
        </h2>
        {saved ? (
          <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-xs font-medium text-emerald-700">
            <CircleCheck className="h-3.5 w-3.5" /> Key saved
          </span>
        ) : (
          <span className="rounded-full bg-zinc-100 px-2 py-0.5 text-xs font-medium text-zinc-600">Not connected</span>
        )}
      </div>

      {saved ? (
        <p className="mt-2 text-sm text-zinc-600">
          Using key <span className="font-mono text-zinc-900">{saved.hint}</span>
        </p>
      ) : (
        <p className="mt-2 text-sm text-zinc-600">Let the Web Search skill search the live web and news with your own Tavily key.</p>
      )}

      <div className="mt-4 rounded-xl bg-zinc-50 p-3">
        <p className="mb-2 flex items-center gap-1.5 text-xs font-medium text-zinc-700">
          <ShieldCheck className="h-3.5 w-3.5" /> How your key is used:
        </p>
        <ul className="space-y-1 text-xs text-zinc-600">
          <li>
            • Get a free key (1,000 searches a month) at{" "}
            <a href="https://app.tavily.com" target="_blank" rel="noreferrer" className="underline">
              app.tavily.com
            </a>
            .
          </li>
          <li>• Searches count against your own Tavily plan.</li>
          <li>• Stored encrypted on the gateway and never shown to your AI client.</li>
        </ul>
      </div>

      {state.ok && <p className="mt-3 text-sm text-emerald-700">Key checked with Tavily and saved.</p>}
      {state.error && <p className="mt-3 text-sm text-red-700">{state.error}</p>}

      {showForm ? (
        <form action={formAction} className="mt-4 space-y-2">
          <input
            name="api_key"
            type="password"
            required
            autoComplete="off"
            placeholder="API key (tvly-...)"
            className="w-full rounded-lg border border-zinc-200 px-3 py-2 font-mono text-sm outline-none focus:border-zinc-400"
          />
          <div className="flex gap-2">
            <button
              disabled={pending}
              className="rounded-lg bg-zinc-900 px-3.5 py-2 text-sm font-medium text-white hover:bg-zinc-800 disabled:opacity-60"
            >
              {pending ? "Checking..." : "Save key"}
            </button>
            {saved && (
              <button type="button" onClick={() => setEditing(false)} className="rounded-lg border border-zinc-200 px-3 py-1.5 text-sm text-zinc-700 hover:bg-zinc-50">
                Cancel
              </button>
            )}
          </div>
        </form>
      ) : (
        <>
          <p className="mt-3 flex-1 text-xs text-zinc-500">{usedBy.length > 0 ? `Used by: ${usedBy.join(", ")}` : ""}</p>
          <div className="mt-4 flex gap-2">
            <button onClick={() => setEditing(true)} className="rounded-lg border border-zinc-200 px-3 py-1.5 text-sm font-medium text-zinc-700 hover:bg-zinc-50">
              Replace key
            </button>
            <form action={removeTavilyKey}>
              <button className="rounded-lg border border-red-200 px-3 py-1.5 text-sm font-medium text-red-700 hover:bg-red-50">Remove</button>
            </form>
          </div>
        </>
      )}
    </article>
  );
}
