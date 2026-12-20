import {
  Activity,
  ArrowRight,
  Coins,
  GitBranch,
  KeyRound,
  LayoutGrid,
  Lock,
  Plug,
  ShieldCheck,
  Upload,
  type LucideIcon,
} from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { Logo } from "@/components/logo";
import { SkillIcon } from "@/components/skill-icon";
import { getSkillCatalog, type PlannedSkill, type Skill } from "@/lib/skills";

// Public landing page. Signed-in visitors never see it: the proxy sends "/" to /dashboard for them.

export const metadata: Metadata = {
  title: "openGate: one MCP URL for every skill your AI needs",
  description:
    "Give Claude, Cursor and any MCP client ready-made skills with one URL and one API key. Switch skills on, pay per call with credits, or publish your own.",
};

const SIGNUP = "/login?mode=signup";
const LOGIN = "/login";

const STEPS = [
  { title: "Create a free account", body: "Sign up with your email. Every new account starts with 100 free credits." },
  { title: "Switch on the skills you want", body: "Pick from built-in and community skills. Your AI only ever sees the ones you turned on." },
  { title: "Paste one URL into your AI", body: "Add openGate as a remote MCP server in Claude, Claude Code, Cursor or any MCP client, with your API key." },
];

const FEATURES: { icon: LucideIcon; title: string; body: string }[] = [
  {
    icon: LayoutGrid,
    title: "Skills you switch on and off",
    body: "Each skill shows its tools and its cost. Turn one on and it appears in your AI client right away.",
  },
  {
    icon: KeyRound,
    title: "One URL, one API key",
    body: "Create and revoke keys whenever you like. Copy the MCP URL or a one-line Claude Code command.",
  },
  {
    icon: Coins,
    title: "Pay per call with credits",
    body: "Every skill has a clear price per call, and some are free. Failed calls are never charged.",
  },
  {
    icon: Activity,
    title: "Usage you can check",
    body: "See your balance and every tool call from the last 30 days, with its skill, result and cost.",
  },
  {
    icon: Plug,
    title: "Connected accounts, kept safe",
    body: "Connect Google once so skills can create calendar events and Gmail drafts. Tokens stay encrypted and are never shown to your AI.",
  },
  {
    icon: ShieldCheck,
    title: "Drafts, not surprises",
    body: "Skills that act for you create drafts and only use people you named. Nothing is emailed until you send it.",
  },
];

const CLIENTS = ["Claude", "Claude Code", "Cursor", "Any MCP client"];

function creditLabel(cost: number) {
  return cost === 0 ? "Free" : `${cost} credit${cost === 1 ? "" : "s"} / call`;
}

function SkillCard({ skill, badge }: { skill: Skill | PlannedSkill; badge?: string }) {
  return (
    <article className="flex flex-col rounded-2xl border border-zinc-200 bg-white p-5 shadow-sm">
      <div className="flex items-center gap-3">
        <SkillIcon icon={skill.icon} category={skill.category} />
        <div className="min-w-0">
          <p className="truncate text-sm font-semibold text-zinc-900">{skill.name}</p>
          <p className="text-xs capitalize text-zinc-500">{skill.category}</p>
        </div>
      </div>
      <p className="mt-3 line-clamp-4 flex-1 text-sm text-zinc-600">{skill.description}</p>
      <div className="mt-4 flex flex-wrap items-center gap-2">
        <span className="rounded-full bg-zinc-100 px-2 py-0.5 text-xs font-medium text-zinc-700">
          {badge ?? creditLabel(skill.credit_cost)}
        </span>
        {"required_oauth" in skill && skill.required_oauth.includes("google") && (
          <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-xs font-medium text-indigo-700">Uses Google</span>
        )}
        {"author" in skill && skill.author && (
          <span className="text-xs text-zinc-500">by {skill.author}</span>
        )}
      </div>
    </article>
  );
}

export default async function LandingPage() {
  const { skills, community, comingSoon } = await getSkillCatalog(8_000);
  const featured = [...skills].sort((a, b) => b.credit_cost - a.credit_cost);

  return (
    <div className="min-h-screen bg-zinc-50">
      <header className="sticky top-0 z-10 border-b border-zinc-200 bg-zinc-50/90 backdrop-blur">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-3 sm:px-6">
          <Link href="/" aria-label="openGate home">
            <Logo />
          </Link>
          <nav className="flex items-center gap-1 text-sm">
            <a href="#how" className="hidden rounded-lg px-3 py-2 text-zinc-600 hover:text-zinc-900 sm:block">How it works</a>
            <a href="#skills" className="hidden rounded-lg px-3 py-2 text-zinc-600 hover:text-zinc-900 sm:block">Skills</a>
            <a href="#creators" className="hidden rounded-lg px-3 py-2 text-zinc-600 hover:text-zinc-900 sm:block">For creators</a>
            <Link href={LOGIN} className="rounded-lg px-3 py-2 font-medium text-zinc-700 hover:text-zinc-900">Log in</Link>
            <Link href={SIGNUP} className="rounded-lg bg-zinc-900 px-3 py-2 font-medium text-white hover:bg-zinc-800">Sign up</Link>
          </nav>
        </div>
      </header>

      <main>
        {/* Hero */}
        <section className="mx-auto max-w-6xl px-4 pb-16 pt-16 sm:px-6 sm:pt-24">
          <div className="mx-auto max-w-3xl text-center">
            <p className="inline-flex items-center gap-2 rounded-full border border-zinc-200 bg-white px-3 py-1 text-xs font-medium text-zinc-600">
              Remote MCP server · 100 free credits to start
            </p>
            <h1 className="mt-6 text-4xl font-semibold tracking-tight text-zinc-900 sm:text-5xl">
              One URL gives your AI every skill it needs
            </h1>
            <p className="mx-auto mt-5 max-w-2xl text-lg text-zinc-600">
              openGate is a skill store for AI agents. Switch on ready-made skills like invoice processing, lead research
              and meeting follow-ups, then paste one MCP URL into Claude, Cursor or any MCP client.
            </p>
            <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
              <Link href={SIGNUP} className="inline-flex items-center gap-2 rounded-lg bg-zinc-900 px-5 py-2.5 text-sm font-medium text-white hover:bg-zinc-800">
                Get started free <ArrowRight className="h-4 w-4" aria-hidden />
              </Link>
              <Link href={LOGIN} className="rounded-lg border border-zinc-300 bg-white px-5 py-2.5 text-sm font-medium text-zinc-800 hover:bg-zinc-100">
                Log in
              </Link>
            </div>
          </div>

          <div className="mx-auto mt-14 max-w-3xl overflow-hidden rounded-2xl border border-zinc-200 bg-zinc-900 shadow-sm">
            <div className="flex items-center gap-1.5 border-b border-white/10 px-4 py-2.5">
              <span className="h-2.5 w-2.5 rounded-full bg-zinc-600" />
              <span className="h-2.5 w-2.5 rounded-full bg-zinc-600" />
              <span className="h-2.5 w-2.5 rounded-full bg-zinc-600" />
              <span className="ml-2 text-xs text-zinc-400">Connect in one line</span>
            </div>
            <pre className="overflow-x-auto px-5 py-4 font-mono text-[13px] leading-relaxed text-zinc-100">
              <span className="text-zinc-500"># Claude Code</span>
              {"\n"}claude mcp add --transport http opengate https://…/mcp \{"\n"}  --header{" "}
              <span className="text-emerald-300">&quot;Authorization: Bearer sk_live_…&quot;</span>
            </pre>
          </div>
          <p className="mt-4 text-center text-xs text-zinc-500">Works with {CLIENTS.join(" · ")}</p>
        </section>

        {/* How it works */}
        <section id="how" className="border-y border-zinc-200 bg-white">
          <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6">
            <h2 className="text-2xl font-semibold tracking-tight text-zinc-900">How it works</h2>
            <p className="mt-2 max-w-2xl text-sm text-zinc-600">Three steps, and no servers or code on your side.</p>
            <ol className="mt-8 grid gap-4 sm:grid-cols-3">
              {STEPS.map((step, i) => (
                <li key={step.title} className="rounded-2xl border border-zinc-200 bg-zinc-50 p-5">
                  <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-zinc-900 text-sm font-semibold text-white">
                    {i + 1}
                  </span>
                  <p className="mt-4 text-sm font-semibold text-zinc-900">{step.title}</p>
                  <p className="mt-1 text-sm text-zinc-600">{step.body}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>

        {/* Features */}
        <section className="mx-auto max-w-6xl px-4 py-16 sm:px-6">
          <h2 className="text-2xl font-semibold tracking-tight text-zinc-900">Everything you get</h2>
          <p className="mt-2 max-w-2xl text-sm text-zinc-600">A dashboard to control what your AI can do, and what it costs.</p>
          <div className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {FEATURES.map(({ icon: Icon, title, body }) => (
              <div key={title} className="rounded-2xl border border-zinc-200 bg-white p-5 shadow-sm">
                <span className="flex h-10 w-10 items-center justify-center rounded-lg bg-zinc-100 text-zinc-800">
                  <Icon className="h-5 w-5" aria-hidden />
                </span>
                <p className="mt-4 text-sm font-semibold text-zinc-900">{title}</p>
                <p className="mt-1 text-sm text-zinc-600">{body}</p>
              </div>
            ))}
          </div>
        </section>

        {/* Skills showcase */}
        <section id="skills" className="border-y border-zinc-200 bg-white">
          <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6">
            <div className="flex flex-wrap items-end justify-between gap-3">
              <div>
                <h2 className="text-2xl font-semibold tracking-tight text-zinc-900">Skills available today</h2>
                <p className="mt-2 max-w-2xl text-sm text-zinc-600">
                  Built for real work: Indian GST invoices, B2B sales, meetings and research. New skills appear here as
                  soon as they ship.
                </p>
              </div>
              <Link href={SIGNUP} className="text-sm font-medium text-zinc-800 underline underline-offset-2 hover:text-zinc-900">
                Switch them on
              </Link>
            </div>
            {featured.length > 0 ? (
              <div className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                {featured.map((s) => (
                  <SkillCard key={s.slug} skill={s} />
                ))}
              </div>
            ) : (
              <p className="mt-8 rounded-xl border border-dashed border-zinc-300 bg-zinc-50 p-5 text-sm text-zinc-600">
                The skill list can&apos;t be loaded right now. Sign up to see every skill.
              </p>
            )}

            {community.length > 0 && (
              <>
                <h3 className="mt-12 text-sm font-semibold text-zinc-900">From the community</h3>
                <div className="mt-3 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                  {community.map((s) => (
                    <SkillCard key={s.slug} skill={s} />
                  ))}
                </div>
              </>
            )}

            {comingSoon.length > 0 && (
              <>
                <h3 className="mt-12 text-sm font-semibold text-zinc-900">Coming soon</h3>
                <div className="mt-3 grid gap-4 opacity-80 sm:grid-cols-2 lg:grid-cols-3">
                  {comingSoon.map((s) => (
                    <SkillCard key={s.slug} skill={s} badge="Coming soon" />
                  ))}
                </div>
              </>
            )}
          </div>
        </section>

        {/* Creators */}
        <section id="creators" className="mx-auto max-w-6xl px-4 py-16 sm:px-6">
          <div className="grid gap-8 rounded-2xl border border-zinc-200 bg-white p-6 shadow-sm sm:p-10 lg:grid-cols-2">
            <div>
              <p className="text-xs font-medium uppercase tracking-wide text-zinc-500">For creators</p>
              <h2 className="mt-2 text-2xl font-semibold tracking-tight text-zinc-900">Publish your own skill</h2>
              <p className="mt-3 text-sm text-zinc-600">
                Built an MCP server? Publish it from a public GitHub repo and every openGate user can switch it on.
                You host it; openGate lists it, forwards calls to it and handles keys and credits.
              </p>
              <Link href={SIGNUP} className="mt-6 inline-flex items-center gap-2 rounded-lg bg-zinc-900 px-4 py-2 text-sm font-medium text-white hover:bg-zinc-800">
                Start publishing <ArrowRight className="h-4 w-4" aria-hidden />
              </Link>
            </div>
            <ul className="space-y-4 text-sm">
              {[
                { icon: GitBranch, title: "Connect GitHub and pick a repo", body: "Add an opengate.yaml manifest that points to your server." },
                { icon: Upload, title: "Submit for review", body: "openGate reads your tool list. After review, your skill shows up for every user." },
                { icon: Lock, title: "Private by design", body: "Your server gets only the tool inputs and a skill secret, never a user's API key, email or accounts." },
              ].map(({ icon: Icon, title, body }) => (
                <li key={title} className="flex gap-3">
                  <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-zinc-100 text-zinc-800">
                    <Icon className="h-4.5 w-4.5" aria-hidden />
                  </span>
                  <div>
                    <p className="font-semibold text-zinc-900">{title}</p>
                    <p className="mt-0.5 text-zinc-600">{body}</p>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        </section>

        {/* Final CTA */}
        <section className="mx-auto max-w-6xl px-4 pb-20 sm:px-6">
          <div className="rounded-2xl bg-zinc-900 px-6 py-12 text-center sm:px-10">
            <h2 className="text-2xl font-semibold tracking-tight text-white">Give your AI real skills today</h2>
            <p className="mx-auto mt-2 max-w-xl text-sm text-zinc-400">Sign up in a minute and get 100 free credits. No card needed.</p>
            <div className="mt-6 flex flex-wrap justify-center gap-3">
              <Link href={SIGNUP} className="rounded-lg bg-white px-5 py-2.5 text-sm font-medium text-zinc-900 hover:bg-zinc-200">Sign up free</Link>
              <Link href={LOGIN} className="rounded-lg border border-zinc-700 px-5 py-2.5 text-sm font-medium text-white hover:bg-zinc-800">Log in</Link>
            </div>
          </div>
        </section>
      </main>

      <footer className="border-t border-zinc-200">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-4 py-6 text-xs text-zinc-500 sm:px-6">
          <Logo compact />
          <p>© {new Date().getFullYear()} openGate</p>
        </div>
      </footer>
    </div>
  );
}
