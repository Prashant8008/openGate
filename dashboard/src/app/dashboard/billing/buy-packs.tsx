"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { createCreditOrder, verifyCreditPayment } from "../actions";

export type Pack = { id: string; credits: number; price: string; note: string; featured: boolean };

type RazorpayResponse = { razorpay_order_id: string; razorpay_payment_id: string; razorpay_signature: string };
type RazorpayInstance = { open: () => void; on: (event: string, cb: (r: { error?: { description?: string } }) => void) => void };
declare global {
  interface Window {
    Razorpay?: new (options: Record<string, unknown>) => RazorpayInstance;
  }
}

const CHECKOUT_JS = "https://checkout.razorpay.com/v1/checkout.js";

function loadCheckout(): Promise<boolean> {
  if (window.Razorpay) return Promise.resolve(true);
  return new Promise((resolve) => {
    const script = document.createElement("script");
    script.src = CHECKOUT_JS;
    script.onload = () => resolve(true);
    script.onerror = () => resolve(false);
    document.body.appendChild(script);
  });
}

export function BuyPacks({ packs, enabled }: { packs: Pack[]; enabled: boolean }) {
  const router = useRouter();
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  async function buy(pack: Pack) {
    setMessage(null);
    setBusy(pack.id);
    if (!(await loadCheckout()) || !window.Razorpay) {
      setMessage({ tone: "error", text: "Couldn't load Razorpay Checkout. Check your connection or ad blocker and try again." });
      setBusy(null);
      return;
    }
    const { order, email, error } = await createCreditOrder(pack.id);
    if (!order) {
      setMessage({ tone: "error", text: error ?? "Could not start the payment." });
      setBusy(null);
      return;
    }
    const checkout = new window.Razorpay({
      key: order.key_id,
      order_id: order.order_id,
      amount: order.amount,
      currency: order.currency,
      name: "openGate",
      description: order.description,
      prefill: email ? { email } : undefined,
      theme: { color: "#18181b" },
      handler: async (response: RazorpayResponse) => {
        setBusy(pack.id);
        const result = await verifyCreditPayment(response);
        setBusy(null);
        if (result.error) {
          setMessage({
            tone: "error",
            text: `${result.error} If money was taken, the credits are added automatically within a few minutes.`,
          });
        } else {
          setMessage({ tone: "ok", text: `Payment received. ${result.credits?.toLocaleString("en-IN")} credits added.` });
          router.refresh();
        }
      },
      modal: { ondismiss: () => setBusy(null) },
    });
    checkout.on("payment.failed", (r) => setMessage({ tone: "error", text: r.error?.description ?? "The payment failed. No money was taken." }));
    checkout.open();
  }

  return (
    <>
      {message && (
        <div
          className={`mb-4 rounded-xl border px-4 py-3 text-sm ${
            message.tone === "ok" ? "border-emerald-200 bg-emerald-50 text-emerald-900" : "border-red-200 bg-red-50 text-red-800"
          }`}
        >
          {message.text}
        </div>
      )}
      <div className="grid gap-4 sm:grid-cols-3">
        {packs.map((pack) => (
          <article
            key={pack.id}
            className={`flex flex-col rounded-2xl border bg-white p-5 shadow-sm ${pack.featured ? "border-zinc-900 ring-1 ring-zinc-900/10" : "border-zinc-200"}`}
          >
            <p className="text-xs font-medium text-zinc-500">{pack.note}</p>
            <p className="mt-2 text-2xl font-semibold tabular-nums text-zinc-900">{pack.credits.toLocaleString("en-IN")} credits</p>
            <p className="mt-1 text-sm text-zinc-600">{pack.price}</p>
            <button
              onClick={() => buy(pack)}
              disabled={!enabled || busy !== null}
              className={`mt-5 rounded-lg px-3 py-2 text-sm font-medium ${
                enabled ? "bg-zinc-900 text-white hover:bg-zinc-800 disabled:opacity-60" : "cursor-not-allowed bg-zinc-200 text-zinc-500"
              }`}
            >
              {!enabled ? "Coming soon" : busy === pack.id ? "Opening..." : `Buy for ${pack.price}`}
            </button>
          </article>
        ))}
      </div>
    </>
  );
}
