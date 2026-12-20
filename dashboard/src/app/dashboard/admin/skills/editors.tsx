"use client";

import { ChevronDown, RotateCcw } from "lucide-react";
import { useActionState } from "react";
import { ICON_NAMES, SkillIcon } from "@/components/skill-icon";
import type { Skill } from "@/lib/skills";
import { addPlannedSkill, resetSkill, saveSkillOverride, type ActionResult } from "../actions";

export type Override = {
  slug: string;
  is_enabled: boolean;
  is_planned: boolean;
  name: string | null;
  description: string | null;
  category: string | null;
  icon: string | null;
  credit_cost: number | null;
  updated_at: string;
};

const input = "w-full rounded-md border border-zinc-300 px-2.5 py-1.5 text-sm focus:border-zinc-500 focus:outline-none";

function Field({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <label className="block">
      <span className="text-xs font-medium text-zinc-700">{label}</span>
      {children}
      {hint && <span className="mt-0.5 block text-[11px] text-zinc-400">{hint}</span>}
    </label>
  );
}

function Feedback({ state }: { state: ActionResult }) {
  if (state.error) return <span className="text-xs text-red-600">{state.error}</span>;
  if (state.ok) return <span className="text-xs text-emerald-700">{state.ok}</span>;
  return null;
}

export function SkillEditor({
  skill,
  yaml,
  enabled,
  override,
}: {
  skill: Skill;
  yaml: Skill;
  enabled: boolean;
  override: Override | null;
}) {
  const [state, action, pending] = useActionState<ActionResult, FormData>(saveSkillOverride, {});
  const changed = override && ["name", "description", "category", "icon", "credit_cost"].some((k) => override[k as keyof Override] !== null);

  return (
    <details className="group rounded-2xl border border-zinc-200 bg-white shadow-sm">
      <summary className="flex cursor-pointer list-none items-center gap-3 px-5 py-3">
        <SkillIcon icon={skill.icon} category={skill.category} size="sm" />
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-medium text-zinc-900">
            {skill.name} <code className="ml-1 text-xs font-normal text-zinc-400">{skill.slug}</code>
          </p>
          <p className="truncate text-xs text-zinc-500">
            {skill.category} · {skill.credit_cost} credit{skill.credit_cost === 1 ? "" : "s"} · {skill.tools.length} tool
            {skill.tools.length === 1 ? "" : "s"}
          </p>
        </div>
        {changed && <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-xs font-medium text-indigo-700">edited</span>}
        <span
          className={`rounded-full px-2 py-0.5 text-xs font-medium ${enabled ? "bg-emerald-50 text-emerald-700" : "bg-zinc-100 text-zinc-500"}`}
        >
          {enabled ? "Live" : "Off for everyone"}
        </span>
        <ChevronDown className="h-4 w-4 text-zinc-400 transition-transform group-open:rotate-180" aria-hidden />
      </summary>

      <form action={action} className="grid gap-4 border-t border-zinc-100 p-5 sm:grid-cols-2">
        <input type="hidden" name="slug" value={skill.slug} />
        <Field label="Name" hint={`skill.yaml: ${yaml.name}`}>
          <input name="name" defaultValue={override?.name ?? ""} placeholder={yaml.name} className={input} maxLength={120} />
        </Field>
        <Field label="Category" hint={`skill.yaml: ${yaml.category}`}>
          <input name="category" defaultValue={override?.category ?? ""} placeholder={yaml.category} className={input} maxLength={60} />
        </Field>
        <Field label="Credit cost per call" hint={`skill.yaml: ${yaml.credit_cost}`}>
          <input
            name="credit_cost"
            type="number"
            min={0}
            max={10000}
            defaultValue={override?.credit_cost ?? ""}
            placeholder={String(yaml.credit_cost)}
            className={input}
          />
        </Field>
        <Field label="Icon" hint={`skill.yaml: ${yaml.icon}`}>
          <select name="icon" defaultValue={override?.icon ?? ""} className={input}>
            <option value="">(use skill.yaml)</option>
            {ICON_NAMES.map((n) => (
              <option key={n} value={n}>{n}</option>
            ))}
          </select>
        </Field>
        <div className="sm:col-span-2">
          <Field label="Description" hint="Shown on the user's skill card.">
            <textarea
              name="description"
              defaultValue={override?.description ?? ""}
              placeholder={yaml.description}
              rows={3}
              className={input}
              maxLength={2000}
            />
          </Field>
        </div>
        <label className="flex items-center gap-2 text-sm text-zinc-800 sm:col-span-2">
          <input type="checkbox" name="is_enabled" defaultChecked={enabled} className="h-4 w-4 accent-zinc-900" />
          Live for users (untick to hide it from everyone and block its calls)
        </label>
        <div className="flex flex-wrap items-center gap-3 sm:col-span-2">
          <button disabled={pending} className="rounded-lg bg-zinc-900 px-3 py-1.5 text-sm font-medium text-white disabled:opacity-50">
            {pending ? "Saving…" : "Save"}
          </button>
          {override && (
            <button
              formAction={resetSkill}
              formNoValidate
              className="inline-flex items-center gap-1 rounded-lg border border-zinc-300 px-3 py-1.5 text-sm text-zinc-700 hover:bg-zinc-50"
            >
              <RotateCcw className="h-3.5 w-3.5" aria-hidden /> Reset to skill.yaml
            </button>
          )}
          <Feedback state={state} />
        </div>
        <p className="text-xs text-zinc-500 sm:col-span-2">Tools: {skill.tools.map((t) => <code key={t} className="mr-2">{t}</code>)}</p>
      </form>
    </details>
  );
}

export function AddSkillForm() {
  const [state, action, pending] = useActionState<ActionResult, FormData>(addPlannedSkill, {});
  return (
    <form action={action} className="grid gap-3 sm:grid-cols-2">
      <Field label="Slug" hint="e.g. invoice_reminder (also the folder name)">
        <input name="slug" required pattern="[a-z][a-z0-9_]{1,63}" className={input} />
      </Field>
      <Field label="Name">
        <input name="name" required maxLength={120} className={input} />
      </Field>
      <Field label="Category" hint="e.g. finance, sales, research">
        <input name="category" required maxLength={60} className={input} />
      </Field>
      <Field label="Credit cost per call">
        <input name="credit_cost" type="number" min={0} max={10000} defaultValue={1} className={input} />
      </Field>
      <Field label="Icon">
        <select name="icon" defaultValue="puzzle" className={input}>
          {ICON_NAMES.map((n) => (
            <option key={n} value={n}>{n}</option>
          ))}
        </select>
      </Field>
      <div className="sm:col-span-2">
        <Field label="Description">
          <textarea name="description" required rows={3} maxLength={2000} className={input} />
        </Field>
      </div>
      <div className="flex items-center gap-3 sm:col-span-2">
        <button disabled={pending} className="rounded-lg bg-zinc-900 px-3 py-1.5 text-sm font-medium text-white disabled:opacity-50">
          {pending ? "Adding…" : "Add as coming soon"}
        </button>
        <Feedback state={state} />
      </div>
    </form>
  );
}

export function PlannedRow({ row }: { row: Override }) {
  return (
    <li className="flex items-center gap-3 px-5 py-3">
      <SkillIcon icon={row.icon ?? "puzzle"} category={row.category ?? ""} size="sm" />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium text-zinc-900">
          {row.name ?? row.slug} <code className="ml-1 text-xs font-normal text-zinc-400">{row.slug}</code>
        </p>
        <p className="truncate text-xs text-zinc-500">{row.description}</p>
      </div>
      <form action={resetSkill}>
        <input type="hidden" name="slug" value={row.slug} />
        <button className="text-xs font-medium text-red-600 hover:underline">Remove</button>
      </form>
    </li>
  );
}
