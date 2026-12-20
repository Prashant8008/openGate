import { CircleCheck, ShieldCheck } from "lucide-react";
import { PageHeader } from "@/components/page-header";
import { getConnections } from "@/lib/gateway";
import { getSkillCatalog } from "@/lib/skills";
import { connectGitHub, connectGoogle, disconnectGitHub, disconnectGoogle } from "../actions";
import { BusinessAppCard } from "./business-app-card";
import { RazorpayCard } from "./razorpay-card";
import { TavilyCard } from "./tavily-card";

const NOTICES: Record<string, { text: string; tone: "ok" | "warn" | "error" }> = {
  connected: { text: "Google connected. Skills that need Google can now act on your account.", tone: "ok" },
  partial: { text: "Google connected, but some permissions were not allowed. Reconnect and tick every box to use all Google skills.", tone: "warn" },
  disconnected: { text: "Google disconnected. Access was revoked at Google and the stored tokens were deleted.", tone: "ok" },
  cancelled: { text: "Google connection cancelled. Nothing was saved.", tone: "warn" },
  expired: { text: "That sign-in link expired. Please click Connect again.", tone: "error" },
  unavailable: { text: "Google sign-in isn't available right now (the gateway is down or not configured).", tone: "error" },
  error: { text: "Something went wrong talking to Google. Please try again.", tone: "error" },
};
const GITHUB_NOTICES: Record<string, { text: string; tone: "ok" | "warn" | "error" }> = {
  connected: { text: "GitHub connected. You can now publish skills from your repositories.", tone: "ok" },
  disconnected: { text: "GitHub disconnected. Access was revoked and the stored token was deleted.", tone: "ok" },
  cancelled: { text: "GitHub connection cancelled. Nothing was saved.", tone: "warn" },
  expired: { text: "That sign-in link expired. Please click Connect again.", tone: "error" },
  unavailable: { text: "GitHub sign-in isn't available right now (the gateway is down or not configured).", tone: "error" },
  error: { text: "Something went wrong talking to GitHub. Please try again.", tone: "error" },
};
const RAZORPAY_NOTICES: Record<string, { text: string; tone: "ok" | "warn" | "error" }> = {
  removed: { text: "Razorpay keys removed from openGate. (They still work in Razorpay; regenerate them there if they leaked.)", tone: "ok" },
  error: { text: "Couldn't remove the Razorpay keys. Please try again.", tone: "error" },
};
const TAVILY_NOTICES: Record<string, { text: string; tone: "ok" | "warn" | "error" }> = {
  removed: { text: "Tavily key removed from openGate. (It still works at Tavily; regenerate it there if it leaked.)", tone: "ok" },
  error: { text: "Couldn't remove the Tavily key. Please try again.", tone: "error" },
};
const ERPNEXT_NOTICES: Record<string, { text: string; tone: "ok" | "warn" | "error" }> = {
  removed: { text: "ERPNext connection removed from openGate. (The API key still works in ERPNext; regenerate it there if it leaked.)", tone: "ok" },
  error: { text: "Couldn't remove the ERPNext connection. Please try again.", tone: "error" },
};
const ODOO_NOTICES: Record<string, { text: string; tone: "ok" | "warn" | "error" }> = {
  removed: { text: "Odoo connection removed from openGate. (The API key still works in Odoo; delete it there if it leaked.)", tone: "ok" },
  error: { text: "Couldn't remove the Odoo connection. Please try again.", tone: "error" },
};
const TONE = {
  ok: "border-emerald-200 bg-emerald-50 text-emerald-900",
  warn: "border-amber-200 bg-amber-50 text-amber-900",
  error: "border-red-200 bg-red-50 text-red-800",
};

const GOOGLE_PERMISSIONS = [
  "See your email address (to show which account is connected)",
  "Create and edit Calendar events",
  "Create email drafts in Gmail (drafts are not sent unless you send them)",
];

export default async function ConnectionsPage({ searchParams }: PageProps<"/dashboard/connections">) {
  const params = await searchParams;
  const notice =
    (typeof params.google === "string" ? NOTICES[params.google] : undefined) ??
    (typeof params.github === "string" ? GITHUB_NOTICES[params.github] : undefined) ??
    (typeof params.razorpay === "string" ? RAZORPAY_NOTICES[params.razorpay] : undefined) ??
    (typeof params.tavily === "string" ? TAVILY_NOTICES[params.tavily] : undefined) ??
    (typeof params.erpnext === "string" ? ERPNEXT_NOTICES[params.erpnext] : undefined) ??
    (typeof params.odoo === "string" ? ODOO_NOTICES[params.odoo] : undefined);
  const [{ connections, error }, { skills }] = await Promise.all([getConnections(), getSkillCatalog()]);
  const google = connections.google;
  const github = connections.github;
  const usedBy = (provider: string) => skills.filter((s) => s.required_oauth.includes(provider)).map((s) => s.name);

  return (
    <>
      <PageHeader
        title="Connections"
        description="Connect an account once and the skills you switch on can act for you. Tokens and keys are stored encrypted on the gateway and are never shown to your AI client."
      />

      {notice && <div className={`mb-5 rounded-xl border px-4 py-3 text-sm ${TONE[notice.tone]}`}>{notice.text}</div>}
      {error && !notice && <div className={`mb-5 rounded-xl border px-4 py-3 text-sm ${TONE.error}`}>{error}</div>}

      <div className="grid gap-4 lg:grid-cols-2">
        <article className="flex flex-col rounded-2xl border border-zinc-200 bg-white p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <h2 className="flex items-center gap-2 font-semibold text-zinc-900">
              <GoogleMark /> Google
            </h2>
            {google ? (
              <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-xs font-medium text-emerald-700">
                <CircleCheck className="h-3.5 w-3.5" /> Connected
              </span>
            ) : (
              <span className="rounded-full bg-zinc-100 px-2 py-0.5 text-xs font-medium text-zinc-600">Not connected</span>
            )}
          </div>

          {google ? (
            <p className="mt-2 text-sm text-zinc-600">
              Connected as <span className="font-medium text-zinc-900">{google.email ?? "your Google account"}</span>
            </p>
          ) : (
            <p className="mt-2 text-sm text-zinc-600">Calendar and Gmail for meeting follow-ups and more.</p>
          )}

          <div className="mt-4 rounded-xl bg-zinc-50 p-3">
            <p className="mb-2 flex items-center gap-1.5 text-xs font-medium text-zinc-700">
              <ShieldCheck className="h-3.5 w-3.5" /> openGate asks Google for:
            </p>
            <ul className="space-y-1 text-xs text-zinc-600">
              {GOOGLE_PERMISSIONS.map((p) => (
                <li key={p}>• {p}</li>
              ))}
            </ul>
          </div>

          <p className="mt-3 flex-1 text-xs text-zinc-500">
            {usedBy("google").length > 0 ? `Used by: ${usedBy("google").join(", ")}` : "No skills use Google yet."}
          </p>

          <div className="mt-4 flex gap-2">
            {google ? (
              <>
                <form action={connectGoogle}>
                  <button className="rounded-lg border border-zinc-200 px-3 py-1.5 text-sm font-medium text-zinc-700 hover:bg-zinc-50">Reconnect</button>
                </form>
                <form action={disconnectGoogle}>
                  <button className="rounded-lg border border-red-200 px-3 py-1.5 text-sm font-medium text-red-700 hover:bg-red-50">Disconnect</button>
                </form>
              </>
            ) : (
              <form action={connectGoogle}>
                <button className="inline-flex items-center gap-2 rounded-lg bg-zinc-900 px-3.5 py-2 text-sm font-medium text-white hover:bg-zinc-800">
                  Connect Google
                </button>
              </form>
            )}
          </div>
        </article>

        <article className="flex flex-col rounded-2xl border border-zinc-200 bg-white p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <h2 className="flex items-center gap-2 font-semibold text-zinc-900">
              <GitHubMark /> GitHub
            </h2>
            {github ? (
              <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-xs font-medium text-emerald-700">
                <CircleCheck className="h-3.5 w-3.5" /> Connected
              </span>
            ) : (
              <span className="rounded-full bg-zinc-100 px-2 py-0.5 text-xs font-medium text-zinc-600">Not connected</span>
            )}
          </div>
          {github ? (
            <p className="mt-2 text-sm text-zinc-600">
              Connected as <span className="font-medium text-zinc-900">@{github.login}</span>
            </p>
          ) : (
            <p className="mt-2 text-sm text-zinc-600">Publish your own skills to the community from a GitHub repository.</p>
          )}
          <div className="mt-4 rounded-xl bg-zinc-50 p-3">
            <p className="mb-2 flex items-center gap-1.5 text-xs font-medium text-zinc-700">
              <ShieldCheck className="h-3.5 w-3.5" /> openGate asks GitHub for:
            </p>
            <ul className="space-y-1 text-xs text-zinc-600">
              <li>• Your public profile (to show your username as the skill&apos;s author)</li>
              <li>• Read access to public data only: no private repos, no write access</li>
            </ul>
          </div>
          <p className="mt-3 flex-1 text-xs text-zinc-500">
            {github ? (
              <>Next: <a href="/dashboard/publish" className="font-medium text-zinc-700 underline">publish a skill</a>.</>
            ) : (
              "Only needed if you want to publish skills."
            )}
          </p>
          <div className="mt-4 flex gap-2">
            {github ? (
              <>
                <form action={connectGitHub}>
                  <button className="rounded-lg border border-zinc-200 px-3 py-1.5 text-sm font-medium text-zinc-700 hover:bg-zinc-50">Reconnect</button>
                </form>
                <form action={disconnectGitHub}>
                  <button className="rounded-lg border border-red-200 px-3 py-1.5 text-sm font-medium text-red-700 hover:bg-red-50">Disconnect</button>
                </form>
              </>
            ) : (
              <form action={connectGitHub}>
                <button className="inline-flex items-center gap-2 rounded-lg bg-zinc-900 px-3.5 py-2 text-sm font-medium text-white hover:bg-zinc-800">
                  Connect GitHub
                </button>
              </form>
            )}
          </div>
        </article>

        <RazorpayCard saved={connections.razorpay} usedBy={usedBy("razorpay")} />
        <TavilyCard saved={connections.tavily} usedBy={usedBy("tavily")} />
        <BusinessAppCard app="erpnext" saved={connections.erpnext} usedBy={usedBy("erpnext")} />
        <BusinessAppCard app="odoo" saved={connections.odoo} usedBy={usedBy("odoo")} />
      </div>
    </>
  );
}

function GitHubMark() {
  return (
    <svg viewBox="0 0 24 24" className="h-4 w-4" aria-hidden fill="currentColor">
      <path d="M12 .5a11.5 11.5 0 0 0-3.64 22.41c.58.1.79-.25.79-.56v-2c-3.2.7-3.87-1.37-3.87-1.37-.53-1.33-1.28-1.69-1.28-1.69-1.05-.72.08-.7.08-.7 1.16.08 1.77 1.19 1.77 1.19 1.03 1.77 2.7 1.26 3.36.96.1-.75.4-1.26.73-1.55-2.56-.29-5.25-1.28-5.25-5.68 0-1.26.45-2.28 1.19-3.09-.12-.29-.52-1.46.11-3.05 0 0 .97-.31 3.17 1.18a11 11 0 0 1 5.77 0c2.2-1.49 3.17-1.18 3.17-1.18.63 1.59.23 2.76.11 3.05.74.81 1.19 1.83 1.19 3.09 0 4.41-2.69 5.39-5.26 5.67.41.36.78 1.06.78 2.14v3.17c0 .31.21.67.8.56A11.5 11.5 0 0 0 12 .5Z" />
    </svg>
  );
}

function GoogleMark() {
  return (
    <svg viewBox="0 0 24 24" className="h-4 w-4" aria-hidden>
      <path fill="#4285F4" d="M22.5 12.3c0-.8-.1-1.5-.2-2.2H12v4.2h5.9a5 5 0 0 1-2.2 3.3v2.7h3.5c2-1.9 3.3-4.7 3.3-8Z" />
      <path fill="#34A853" d="M12 23c3 0 5.5-1 7.2-2.7l-3.5-2.7c-1 .7-2.2 1-3.7 1-2.9 0-5.3-1.9-6.2-4.5H2.2v2.8A11 11 0 0 0 12 23Z" />
      <path fill="#FBBC05" d="M5.8 14.1a6.6 6.6 0 0 1 0-4.2V7.1H2.2a11 11 0 0 0 0 9.8l3.6-2.8Z" />
      <path fill="#EA4335" d="M12 5.4c1.6 0 3.1.6 4.2 1.7l3.1-3.1A11 11 0 0 0 2.2 7.1l3.6 2.8C6.7 7.3 9.1 5.4 12 5.4Z" />
    </svg>
  );
}
