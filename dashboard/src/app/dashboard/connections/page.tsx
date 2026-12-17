import { CircleCheck, ShieldCheck } from "lucide-react";
import { PageHeader } from "@/components/page-header";
import { getConnections } from "@/lib/gateway";
import { getSkillCatalog } from "@/lib/skills";
import { connectGoogle, disconnectGoogle } from "../actions";

const NOTICES: Record<string, { text: string; tone: "ok" | "warn" | "error" }> = {
  connected: { text: "Google connected. Skills that need Google can now act on your account.", tone: "ok" },
  partial: { text: "Google connected, but some permissions were not allowed. Reconnect and tick every box to use all Google skills.", tone: "warn" },
  disconnected: { text: "Google disconnected. Access was revoked at Google and the stored tokens were deleted.", tone: "ok" },
  cancelled: { text: "Google connection cancelled. Nothing was saved.", tone: "warn" },
  expired: { text: "That sign-in link expired. Please click Connect again.", tone: "error" },
  unavailable: { text: "Google sign-in isn't available right now (the gateway is down or not configured).", tone: "error" },
  error: { text: "Something went wrong talking to Google. Please try again.", tone: "error" },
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
  const notice = typeof params.google === "string" ? NOTICES[params.google] : undefined;
  const [{ connections, error }, { skills }] = await Promise.all([getConnections(), getSkillCatalog()]);
  const google = connections.google;
  const usedBy = (provider: string) => skills.filter((s) => s.required_oauth.includes(provider)).map((s) => s.name);

  return (
    <>
      <PageHeader
        title="Connections"
        description="Connect an account once and the skills you switch on can act for you. Tokens are stored encrypted on the gateway and are never shown to your AI client."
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
            <h2 className="font-semibold text-zinc-900">GitHub</h2>
            <span className="rounded-full bg-zinc-100 px-2 py-0.5 text-xs font-medium text-zinc-600">Coming soon</span>
          </div>
          <p className="mt-2 flex-1 text-sm text-zinc-600">Repositories, issues and pull requests.</p>
          <div className="mt-4">
            <button disabled className="cursor-not-allowed rounded-lg border border-zinc-200 px-3 py-1.5 text-sm font-medium text-zinc-400">
              Connect GitHub
            </button>
          </div>
        </article>
      </div>
    </>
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
