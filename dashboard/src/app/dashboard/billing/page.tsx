import { Coins } from "lucide-react";
import { PageHeader } from "@/components/page-header";
import { getUser } from "@/lib/supabase/server";
import { wakeFetch } from "@/lib/wake-fetch";
import { BuyPacks, type Pack } from "./buy-packs";

// Shown if the gateway can't be reached; the gateway's /billing/packs is the source of truth for prices.
const FALLBACK_PACKS: Pack[] = [
  { id: "starter", credits: 500, price: "₹199", note: "Try more skills", featured: false },
  { id: "popular", credits: 2_000, price: "₹699", note: "Most popular", featured: true },
  { id: "pro", credits: 10_000, price: "₹2,999", note: "For teams and heavy agents", featured: false },
];

async function getPacks(): Promise<{ packs: Pack[]; enabled: boolean; testMode: boolean }> {
  const base = process.env.GATEWAY_URL ?? "http://127.0.0.1:8080";
  try {
    const res = await wakeFetch(`${base}/billing/packs`, { cache: "no-store" });
    if (!res.ok) throw new Error();
    const data = (await res.json()) as { packs: Pack[]; enabled: boolean; test_mode: boolean };
    return { packs: data.packs, enabled: data.enabled, testMode: data.test_mode };
  } catch {
    return { packs: FALLBACK_PACKS, enabled: false, testMode: false };
  }
}

export default async function BillingPage() {
  const { supabase, user } = await getUser();
  const [{ data: profile }, { data: purchases }, { packs, enabled, testMode }] = await Promise.all([
    supabase.from("profiles").select("credits, plan_tier").eq("id", user!.id).single(),
    supabase
      .from("credit_purchases")
      .select("order_id, credits, amount_paise, status, created_at, paid_at")
      .eq("user_id", user!.id)
      .eq("status", "paid")
      .order("created_at", { ascending: false })
      .limit(20),
    getPacks(),
  ]);

  return (
    <>
      <PageHeader title="Billing" description="Top up credits for your skills. Credits never expire." />

      <div className="mb-6 flex items-center gap-4 rounded-2xl border border-zinc-200 bg-white p-5 shadow-sm">
        <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-amber-50 text-amber-600">
          <Coins className="h-5 w-5" aria-hidden />
        </span>
        <div>
          <p className="text-2xl font-semibold tabular-nums text-zinc-900">{profile?.credits ?? 0} credits</p>
          <p className="text-sm capitalize text-zinc-500">{profile?.plan_tier ?? "free"} plan</p>
        </div>
      </div>

      {!enabled && (
        <div className="mb-4 rounded-xl border border-sky-200 bg-sky-50 px-4 py-3 text-sm text-sky-900">
          Payments are coming soon.
        </div>
      )}
      {enabled && testMode && (
        <div className="mb-4 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          Test mode: no real money is charged. Pay with Razorpay&apos;s test UPI id <span className="font-mono">success@razorpay</span> or a
          test card.
        </div>
      )}

      <BuyPacks packs={packs} enabled={enabled} />

      <p className="mt-4 text-xs text-zinc-500">Payments are processed by Razorpay (UPI, cards, netbanking, wallets).</p>

      {purchases && purchases.length > 0 && (
        <section className="mt-8">
          <h2 className="mb-3 text-sm font-semibold text-zinc-900">Purchase history</h2>
          <div className="overflow-hidden rounded-2xl border border-zinc-200 bg-white shadow-sm">
            <table className="w-full text-sm">
              <thead className="bg-zinc-50 text-left text-xs text-zinc-500">
                <tr>
                  <th className="px-4 py-2 font-medium">Date</th>
                  <th className="px-4 py-2 font-medium">Credits</th>
                  <th className="px-4 py-2 font-medium">Amount</th>
                  <th className="px-4 py-2 font-medium">Order</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-100">
                {purchases.map((p) => (
                  <tr key={p.order_id}>
                    <td className="px-4 py-2 text-zinc-700">{new Date(p.paid_at ?? p.created_at).toLocaleDateString("en-IN", { dateStyle: "medium" })}</td>
                    <td className="px-4 py-2 tabular-nums text-zinc-900">+{p.credits.toLocaleString("en-IN")}</td>
                    <td className="px-4 py-2 tabular-nums text-zinc-700">₹{(p.amount_paise / 100).toLocaleString("en-IN")}</td>
                    <td className="px-4 py-2 font-mono text-xs text-zinc-500">{p.order_id}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </>
  );
}
