"use client";

import { CircleCheck, IndianRupee, ShieldCheck } from "lucide-react";
import { useActionState, useState } from "react";
import { removeRazorpayKeys, saveRazorpayKeys } from "../actions";

type Saved = { hint: string; mode: "test" | "live" } | undefined;

export function RazorpayCard({ saved, usedBy }: { saved: Saved; usedBy: string[] }) {
  const [state, formAction, pending] = useActionState(saveRazorpayKeys, {});
  const [editing, setEditing] = useState(!saved);
  const showForm = editing && !state.ok;

  return (
    <article className="flex flex-col rounded-2xl border border-zinc-200 bg-white p-5 shadow-sm">
      <div className="flex items-center justify-between">
        <h2 className="flex items-center gap-2 font-semibold text-zinc-900">
          <IndianRupee className="h-4 w-4 text-sky-700" aria-hidden /> Razorpay
        </h2>
        {saved ? (
          <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-xs font-medium text-emerald-700">
            <CircleCheck className="h-3.5 w-3.5" /> {saved.mode === "live" ? "Live keys" : "Test keys"}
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
        <p className="mt-2 text-sm text-zinc-600">Create payment links and invoices and check payments on your own Razorpay account.</p>
      )}

      <div className="mt-4 rounded-xl bg-zinc-50 p-3">
        <p className="mb-2 flex items-center gap-1.5 text-xs font-medium text-zinc-700">
          <ShieldCheck className="h-3.5 w-3.5" /> How your keys are used:
        </p>
        <ul className="space-y-1 text-xs text-zinc-600">
          <li>• Get them in Razorpay: Account &amp; Settings → API Keys. Test keys (rzp_test_) are a safe way to try it.</li>
          <li>• Stored encrypted on the gateway and never shown to your AI client.</li>
          <li>• Customers are only notified when you ask; invoices start as drafts.</li>
        </ul>
      </div>

      {state.ok && <p className="mt-3 text-sm text-emerald-700">Keys checked with Razorpay and saved.</p>}
      {state.error && <p className="mt-3 text-sm text-red-700">{state.error}</p>}

      {showForm ? (
        <form action={formAction} className="mt-4 space-y-2">
          <input
            name="key_id"
            required
            autoComplete="off"
            placeholder="Key Id (rzp_test_...)"
            className="w-full rounded-lg border border-zinc-200 px-3 py-2 font-mono text-sm outline-none focus:border-zinc-400"
          />
          <input
            name="key_secret"
            type="password"
            required
            autoComplete="off"
            placeholder="Key Secret"
            className="w-full rounded-lg border border-zinc-200 px-3 py-2 font-mono text-sm outline-none focus:border-zinc-400"
          />
          <div className="flex gap-2">
            <button
              disabled={pending}
              className="rounded-lg bg-zinc-900 px-3.5 py-2 text-sm font-medium text-white hover:bg-zinc-800 disabled:opacity-60"
            >
              {pending ? "Checking..." : "Save keys"}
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
              Replace keys
            </button>
            <form action={removeRazorpayKeys}>
              <button className="rounded-lg border border-red-200 px-3 py-1.5 text-sm font-medium text-red-700 hover:bg-red-50">Remove</button>
            </form>
          </div>
        </>
      )}
    </article>
  );
}
