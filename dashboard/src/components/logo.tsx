export function Logo({ compact = false }: { compact?: boolean }) {
  return (
    <span className="inline-flex items-center gap-2">
      <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-zinc-900 text-white">
        <svg viewBox="0 0 24 24" className="h-4.5 w-4.5" fill="none" stroke="currentColor" strokeWidth="2.2" aria-hidden>
          <path d="M5 20V9a7 7 0 0 1 14 0v11" strokeLinecap="round" />
          <path d="M9 20v-6h6v6" strokeLinejoin="round" />
        </svg>
      </span>
      {!compact && <span className="text-base font-semibold tracking-tight text-zinc-900">openGate</span>}
    </span>
  );
}
