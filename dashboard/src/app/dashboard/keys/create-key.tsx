"use client";

import { Plus, TriangleAlert } from "lucide-react";
import { useState, useTransition } from "react";
import { CopyButton } from "@/components/copy-button";
import { createApiKey } from "../actions";

export function CreateKey() {
  const [pending, startTransition] = useTransition();
  const [key, setKey] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  return (
    <>
      <button
        onClick={() =>
          startTransition(async () => {
            setError(null);
            const result = await createApiKey();
            if (result.key) setKey(result.key);
            else setError(result.error ?? "Could not create a key.");
          })
        }
        disabled={pending}
        className="inline-flex items-center gap-1.5 rounded-lg bg-zinc-900 px-3.5 py-2 text-sm font-medium text-white hover:bg-zinc-800 disabled:opacity-60"
      >
        <Plus className="h-4 w-4" aria-hidden /> {pending ? "Creating…" : "Create key"}
      </button>
      {error && <p className="w-full text-sm text-red-700">{error}</p>}

      {key && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-zinc-900/40 px-4" role="dialog" aria-modal="true">
          <div className="w-full max-w-lg rounded-2xl bg-white p-6 shadow-xl">
            <h2 className="text-lg font-semibold text-zinc-900">Your new API key</h2>
            <p className="mt-2 flex items-start gap-2 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900">
              <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
              Copy it now. For your security it is shown only once; we store just a fingerprint of it.
            </p>
            <div className="mt-4 flex items-center gap-2">
              <code className="min-w-0 flex-1 overflow-x-auto whitespace-nowrap rounded-lg bg-zinc-100 px-3 py-2 font-mono text-sm">{key}</code>
              <CopyButton value={key} />
            </div>
            <div className="mt-6 flex justify-end">
              <button onClick={() => setKey(null)} className="rounded-lg bg-zinc-900 px-4 py-2 text-sm font-medium text-white hover:bg-zinc-800">
                I&apos;ve saved it
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
