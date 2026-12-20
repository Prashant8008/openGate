"use client";

import { ChevronDown, Clock, Coins, ExternalLink, Lock, Users, Wrench } from "lucide-react";
import { useMemo, useOptimistic, useState, useTransition } from "react";
import { SkillIcon } from "@/components/skill-icon";
import type { Skill } from "@/lib/skills";
import { setSkillEnabled } from "./actions";

function costLabel(cost: number) {
  return cost === 0 ? "Free" : `${cost} credit${cost === 1 ? "" : "s"} / call`;
}

export function SkillGrid({
  skills,
  initialEnabled,
  connectedProviders,
}: {
  skills: Skill[];
  initialEnabled: string[];
  connectedProviders: string[];
}) {
  const [category, setCategory] = useState("all");
  const [enabled, setOptimistic] = useOptimistic(
    new Set(initialEnabled),
    (current: Set<string>, change: { slug: string; on: boolean }) => {
      const next = new Set(current);
      if (change.on) next.add(change.slug);
      else next.delete(change.slug);
      return next;
    },
  );
  const [, startTransition] = useTransition();
  const [error, setError] = useState<string | null>(null);

  const categories = useMemo(() => ["all", ...Array.from(new Set(skills.map((s) => s.category))).sort()], [skills]);
  const shown = category === "all" ? skills : skills.filter((s) => s.category === category);
  const onCount = skills.filter((s) => enabled.has(s.slug)).length;

  function toggle(slug: string, on: boolean) {
    setError(null);
    startTransition(async () => {
      setOptimistic({ slug, on });
      const result = await setSkillEnabled(slug, on);
      if (result.error) setError(result.error);
    });
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap gap-2">
          {categories.map((c) => (
            <button
              key={c}
              onClick={() => setCategory(c)}
              className={`rounded-full px-3 py-1 text-sm font-medium capitalize ${
                category === c ? "bg-zinc-900 text-white" : "border border-zinc-200 bg-white text-zinc-700 hover:bg-zinc-50"
              }`}
            >
              {c === "all" ? `All (${skills.length})` : c}
            </button>
          ))}
        </div>
        <p className="text-sm text-zinc-600">
          <span className="font-semibold text-zinc-900">{onCount}</span> of {skills.length} skills on
        </p>
      </div>

      {error && <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>}

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {shown.map((skill) => (
          <SkillCard
            key={skill.slug}
            skill={skill}
            on={enabled.has(skill.slug)}
            missingOauth={skill.required_oauth.filter((p) => !connectedProviders.includes(p))}
            onToggle={(on) => toggle(skill.slug, on)}
          />
        ))}
      </div>
    </div>
  );
}

function SkillCard({
  skill,
  on,
  missingOauth,
  onToggle,
}: {
  skill: Skill;
  on: boolean;
  missingOauth: string[];
  onToggle: (on: boolean) => void;
}) {
  const [open, setOpen] = useState(false);
  const tools = skill.tool_details ?? skill.tools.map((name) => ({ name, description: "", parameters: [] }));

  return (
    <article
      className={`flex flex-col rounded-2xl border bg-white p-5 shadow-sm transition-colors ${
        on ? "border-zinc-900/80 ring-1 ring-zinc-900/10" : "border-zinc-200"
      }`}
    >
      <div className="flex items-start gap-3">
        <SkillIcon icon={skill.icon} category={skill.category} />
        <div className="min-w-0 flex-1">
          <h2 className="font-semibold text-zinc-900">{skill.name}</h2>
          <p className="text-xs capitalize text-zinc-500">{skill.category}</p>
        </div>
        <Switch checked={on} onChange={onToggle} label={`${on ? "Turn off" : "Turn on"} ${skill.name}`} />
      </div>

      <p className="mt-3 flex-1 text-sm leading-relaxed text-zinc-600">{skill.description}</p>

      <div className="mt-4 flex flex-wrap gap-2 text-xs">
        <span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 font-medium ${skill.credit_cost === 0 ? "bg-emerald-50 text-emerald-700" : "bg-amber-50 text-amber-800"}`}>
          <Coins className="h-3 w-3" aria-hidden /> {costLabel(skill.credit_cost)}
        </span>
        <span className="inline-flex items-center gap-1 rounded-full bg-zinc-100 px-2 py-0.5 font-medium text-zinc-700">
          <Wrench className="h-3 w-3" aria-hidden /> {tools.length} tool{tools.length === 1 ? "" : "s"}
        </span>
        <span className="inline-flex items-center gap-1 rounded-full bg-zinc-100 px-2 py-0.5 font-medium text-zinc-700">
          <Clock className="h-3 w-3" aria-hidden /> {skill.timeout_seconds}s max
        </span>
        {skill.community && skill.author && (
          <a
            href={skill.repo_url || `https://github.com/${skill.author}`}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 rounded-full bg-sky-50 px-2 py-0.5 font-medium text-sky-800 hover:bg-sky-100"
          >
            <Users className="h-3 w-3" aria-hidden /> by @{skill.author} <ExternalLink className="h-3 w-3" aria-hidden />
          </a>
        )}
        {skill.required_oauth.map((p) => (
          <span key={p} className="inline-flex items-center gap-1 rounded-full bg-violet-50 px-2 py-0.5 font-medium capitalize text-violet-700">
            <Lock className="h-3 w-3" aria-hidden /> Needs {p}
          </span>
        ))}
      </div>

      {on && missingOauth.length > 0 && (
        <p className="mt-3 rounded-lg bg-violet-50 px-3 py-2 text-xs text-violet-800">
          Connect {missingOauth.join(" and ")} on the Connections page before this skill can run.
        </p>
      )}

      <div className="mt-4 border-t border-zinc-100 pt-3">
        <button
          onClick={() => setOpen(!open)}
          className="flex w-full items-center justify-between text-xs font-medium text-zinc-600 hover:text-zinc-900"
          aria-expanded={open}
        >
          {open ? "Hide tools" : "Show tools"}
          <ChevronDown className={`h-4 w-4 transition-transform ${open ? "rotate-180" : ""}`} aria-hidden />
        </button>
        {open && (
          <ul className="mt-3 space-y-3">
            {tools.map((tool) => (
              <li key={tool.name}>
                <code className="rounded bg-zinc-100 px-1.5 py-0.5 font-mono text-xs text-zinc-900">{tool.name}</code>
                {tool.parameters.length > 0 && (
                  <span className="ml-1.5 font-mono text-[11px] text-zinc-500">({tool.parameters.join(", ")})</span>
                )}
                {tool.description && <p className="mt-1 text-xs leading-relaxed text-zinc-600">{tool.description}</p>}
              </li>
            ))}
          </ul>
        )}
      </div>
    </article>
  );
}

function Switch({ checked, onChange, label }: { checked: boolean; onChange: (v: boolean) => void; label: string }) {
  return (
    <button
      role="switch"
      aria-checked={checked}
      aria-label={label}
      onClick={() => onChange(!checked)}
      className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors ${
        checked ? "bg-emerald-500" : "bg-zinc-300"
      }`}
    >
      <span className={`inline-block h-5 w-5 rounded-full bg-white shadow transition-transform ${checked ? "translate-x-5.5" : "translate-x-0.5"}`} />
    </button>
  );
}
