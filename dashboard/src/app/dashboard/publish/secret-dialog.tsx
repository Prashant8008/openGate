"use client";

import { TriangleAlert } from "lucide-react";
import { CopyButton } from "@/components/copy-button";

/** Shows a skill secret once, like a new API key. */
export function SecretDialog({ secret, onClose }: { secret: string; onClose: () => void }) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-zinc-900/40 px-4" role="dialog" aria-modal="true">
      <div className="w-full max-w-lg rounded-2xl bg-white p-6 shadow-xl">
        <h2 className="text-lg font-semibold text-zinc-900">Your skill secret</h2>
        <p className="mt-2 text-sm text-zinc-600">
          openGate sends this with every call to your server as <code className="rounded bg-zinc-100 px-1">Authorization: Bearer …</code>.
          Set it as the <code className="rounded bg-zinc-100 px-1">OPENGATE_SECRET</code> environment variable on your server and
          redeploy, so only openGate can use it.
        </p>
        <p className="mt-3 flex items-start gap-2 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900">
          <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
          Copy it now. It is shown only once. If you lose it, make a new one from this page.
        </p>
        <div className="mt-4 flex items-center gap-2">
          <code className="min-w-0 flex-1 overflow-x-auto whitespace-nowrap rounded-lg bg-zinc-100 px-3 py-2 font-mono text-sm">{secret}</code>
          <CopyButton value={secret} />
        </div>
        <div className="mt-6 flex justify-end">
          <button onClick={onClose} className="rounded-lg bg-zinc-900 px-4 py-2 text-sm font-medium text-white hover:bg-zinc-800">
            I&apos;ve saved it
          </button>
        </div>
      </div>
    </div>
  );
}
