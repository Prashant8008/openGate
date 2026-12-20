"use client";

import { useActionState } from "react";
import { changePassword, updateName, type FormState } from "./actions";

const INPUT =
  "w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm outline-none focus:border-zinc-900 focus:ring-2 focus:ring-zinc-900/10";
const BUTTON =
  "rounded-lg bg-zinc-900 px-4 py-2 text-sm font-medium text-white hover:bg-zinc-800 disabled:opacity-60";

function Status({ state }: { state: FormState }) {
  if (state.error) return <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{state.error}</p>;
  if (state.message) return <p className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-800">{state.message}</p>;
  return null;
}

export function NameForm({ name }: { name: string }) {
  const [state, action, pending] = useActionState<FormState, FormData>(updateName, {});
  return (
    <form action={action} className="space-y-3">
      <div className="space-y-1.5">
        <label htmlFor="name" className="text-sm font-medium text-zinc-800">Display name</label>
        <input id="name" name="name" defaultValue={name} maxLength={80} autoComplete="name" placeholder="Your name" className={INPUT} />
      </div>
      <Status state={state} />
      <button type="submit" disabled={pending} className={BUTTON}>{pending ? "Saving…" : "Save name"}</button>
    </form>
  );
}

export function PasswordForm() {
  const [state, action, pending] = useActionState<FormState, FormData>(changePassword, {});
  return (
    <form action={action} className="space-y-3" key={state.message ?? "form"}>
      <div className="space-y-1.5">
        <label htmlFor="current" className="text-sm font-medium text-zinc-800">Current password</label>
        <input id="current" name="current" type="password" required autoComplete="current-password" className={INPUT} />
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="space-y-1.5">
          <label htmlFor="next" className="text-sm font-medium text-zinc-800">New password</label>
          <input id="next" name="next" type="password" required minLength={8} autoComplete="new-password" className={INPUT} />
        </div>
        <div className="space-y-1.5">
          <label htmlFor="confirm" className="text-sm font-medium text-zinc-800">Repeat new password</label>
          <input id="confirm" name="confirm" type="password" required minLength={8} autoComplete="new-password" className={INPUT} />
        </div>
      </div>
      <p className="text-xs text-zinc-500">At least 8 characters.</p>
      <Status state={state} />
      <button type="submit" disabled={pending} className={BUTTON}>{pending ? "Saving…" : "Change password"}</button>
    </form>
  );
}
