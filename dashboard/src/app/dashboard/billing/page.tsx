import { Coins } from "lucide-react";
import { PageHeader } from "@/components/page-header";
import { getUser } from "@/lib/supabase/server";

// Placeholder packs until payments (Razorpay/Stripe) are wired up.
const PACKS = [
  { credits: 500, price: "₹199", note: "Try more skills" },
  { credits: 2_000, price: "₹699", note: "Most popular", featured: true },
  { credits: 10_000, price: "₹2,999", note: "For teams and heavy agents" },
];

export default async function BillingPage() {
  const { supabase, user } = await getUser();
  const { data: profile } = await supabase.from("profiles").select("credits, plan_tier").eq("id", user!.id).single();

  return (
    <>
      <PageHeader title="Billing" description="Top up credits for your skills." />

      <div className="mb-6 flex items-center gap-4 rounded-2xl border border-zinc-200 bg-white p-5 shadow-sm">
        <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-amber-50 text-amber-600">
          <Coins className="h-5 w-5" aria-hidden />
        </span>
        <div>
          <p className="text-2xl font-semibold tabular-nums text-zinc-900">{profile?.credits ?? 0} credits</p>
          <p className="text-sm capitalize text-zinc-500">{profile?.plan_tier ?? "free"} plan</p>
        </div>
      </div>

      <div className="mb-4 rounded-xl border border-sky-200 bg-sky-50 px-4 py-3 text-sm text-sky-900">
        Payments are coming soon. Prices below are placeholders.
      </div>

      <div className="grid gap-4 sm:grid-cols-3">
        {PACKS.map((pack) => (
          <article
            key={pack.credits}
            className={`flex flex-col rounded-2xl border bg-white p-5 shadow-sm ${pack.featured ? "border-zinc-900 ring-1 ring-zinc-900/10" : "border-zinc-200"}`}
          >
            <p className="text-xs font-medium text-zinc-500">{pack.note}</p>
            <p className="mt-2 text-2xl font-semibold tabular-nums text-zinc-900">{pack.credits.toLocaleString("en-IN")} credits</p>
            <p className="mt-1 text-sm text-zinc-600">{pack.price}</p>
            <button disabled className="mt-5 cursor-not-allowed rounded-lg bg-zinc-200 px-3 py-2 text-sm font-medium text-zinc-500">
              Buy, coming soon
            </button>
          </article>
        ))}
      </div>
    </>
  );
}
