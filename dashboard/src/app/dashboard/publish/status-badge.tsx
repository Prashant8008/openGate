const STYLES: Record<string, string> = {
  pending: "bg-amber-50 text-amber-800",
  approved: "bg-emerald-50 text-emerald-700",
  rejected: "bg-red-50 text-red-700",
  disabled: "bg-zinc-100 text-zinc-600",
};
const LABELS: Record<string, string> = {
  pending: "Waiting for review",
  approved: "Live",
  rejected: "Not approved",
  disabled: "Turned off",
};

export function StatusBadge({ status }: { status: string }) {
  return (
    <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${STYLES[status] ?? STYLES.disabled}`}>{LABELS[status] ?? status}</span>
  );
}
