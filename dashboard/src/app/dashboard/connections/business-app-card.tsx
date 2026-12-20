"use client";

import { Briefcase, Building, CircleCheck, ShieldCheck } from "lucide-react";
import { useActionState, useState } from "react";
import { removeErpnext, removeOdoo, saveErpnext, saveOdoo } from "../actions";

type Field = { name: string; label: string; placeholder: string; secret?: boolean; optional?: boolean };
type Saved = { site: string; hint?: string; db?: string; login?: string } | undefined;

const APPS = {
  erpnext: {
    title: "ERPNext",
    icon: Building,
    blurb: "Let the ERPNext Organiser skill run your hospital, school, office or projects on your own ERPNext / Frappe site.",
    save: saveErpnext,
    remove: removeErpnext,
    fields: [
      { name: "url", label: "Site address", placeholder: "https://erp.yourcompany.com" },
      { name: "api_key", label: "API Key", placeholder: "API Key" },
      { name: "api_secret", label: "API Secret", placeholder: "API Secret", secret: true },
    ] as Field[],
    help: [
      "In ERPNext open your user (or a dedicated user with only the roles the agent needs) > Settings > API Access > Generate Keys.",
      "The agent can do exactly what that user can do in ERPNext.",
      "Your site must be reachable on the internet (not localhost).",
    ],
  },
  odoo: {
    title: "Odoo",
    icon: Briefcase,
    blurb: "Let the Odoo Organiser skill manage contacts, sales, projects, employees and more in your own Odoo database.",
    save: saveOdoo,
    remove: removeOdoo,
    fields: [
      { name: "url", label: "Odoo address", placeholder: "https://yourcompany.odoo.com" },
      { name: "db", label: "Database", placeholder: "Database (blank = detect)", optional: true },
      { name: "username", label: "Login", placeholder: "Login (usually your email)" },
      { name: "api_key", label: "API key", placeholder: "API key", secret: true },
    ] as Field[],
    help: [
      "In Odoo: your avatar > My Preferences (Profile) > Account Security > New API Key.",
      "The agent gets exactly that user's access rights. Odoo 14 to 19; on odoo.com the external API needs a Custom plan.",
      "Your server must be reachable on the internet (not localhost).",
    ],
  },
} as const;

export function BusinessAppCard({ app, saved, usedBy }: { app: keyof typeof APPS; saved: Saved; usedBy: string[] }) {
  const spec = APPS[app];
  const Icon = spec.icon;
  const [state, formAction, pending] = useActionState(spec.save, {});
  const [editing, setEditing] = useState(!saved);
  const showForm = editing && !state.ok;

  return (
    <article className="flex flex-col rounded-2xl border border-zinc-200 bg-white p-5 shadow-sm">
      <div className="flex items-center justify-between">
        <h2 className="flex items-center gap-2 font-semibold text-zinc-900">
          <Icon className="h-4 w-4 text-violet-700" aria-hidden /> {spec.title}
        </h2>
        {saved ? (
          <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-xs font-medium text-emerald-700">
            <CircleCheck className="h-3.5 w-3.5" /> Connected
          </span>
        ) : (
          <span className="rounded-full bg-zinc-100 px-2 py-0.5 text-xs font-medium text-zinc-600">Not connected</span>
        )}
      </div>

      {saved ? (
        <p className="mt-2 text-sm text-zinc-600">
          <span className="font-mono text-zinc-900">{saved.site}</span>
          {saved.db ? <> · database <span className="font-mono text-zinc-900">{saved.db}</span></> : null}
          {saved.login ? <> · as <span className="font-medium text-zinc-900">{saved.login}</span></> : null}
          {saved.hint ? <> · key <span className="font-mono text-zinc-900">{saved.hint}</span></> : null}
        </p>
      ) : (
        <p className="mt-2 text-sm text-zinc-600">{spec.blurb}</p>
      )}

      <div className="mt-4 rounded-xl bg-zinc-50 p-3">
        <p className="mb-2 flex items-center gap-1.5 text-xs font-medium text-zinc-700">
          <ShieldCheck className="h-3.5 w-3.5" /> How to connect:
        </p>
        <ul className="space-y-1 text-xs text-zinc-600">
          {spec.help.map((line) => (
            <li key={line}>• {line}</li>
          ))}
          <li>• Stored encrypted on the gateway and never shown to your AI client.</li>
        </ul>
      </div>

      {state.ok && <p className="mt-3 text-sm text-emerald-700">Signed in to {spec.title} and saved.</p>}
      {state.error && <p className="mt-3 text-sm text-red-700">{state.error}</p>}

      {showForm ? (
        <form action={formAction} className="mt-4 space-y-2">
          {spec.fields.map((f) => (
            <input
              key={f.name}
              name={f.name}
              type={f.secret ? "password" : "text"}
              required={!f.optional}
              autoComplete="off"
              aria-label={f.label}
              placeholder={f.placeholder}
              className="w-full rounded-lg border border-zinc-200 px-3 py-2 font-mono text-sm outline-none focus:border-zinc-400"
            />
          ))}
          <div className="flex gap-2">
            <button
              disabled={pending}
              className="rounded-lg bg-zinc-900 px-3.5 py-2 text-sm font-medium text-white hover:bg-zinc-800 disabled:opacity-60"
            >
              {pending ? "Checking..." : `Connect ${spec.title}`}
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
              Change
            </button>
            <form action={spec.remove}>
              <button className="rounded-lg border border-red-200 px-3 py-1.5 text-sm font-medium text-red-700 hover:bg-red-50">Remove</button>
            </form>
          </div>
        </>
      )}
    </article>
  );
}
