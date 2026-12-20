"use client";

import { Activity, CircleUser, CreditCard, KeyRound, LayoutGrid, Plug, ShieldCheck, Upload } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  { href: "/dashboard", label: "Skills", icon: LayoutGrid },
  { href: "/dashboard/keys", label: "API keys", icon: KeyRound },
  { href: "/dashboard/usage", label: "Usage", icon: Activity },
  { href: "/dashboard/connections", label: "Connections", icon: Plug },
  { href: "/dashboard/publish", label: "Publish", icon: Upload },
  { href: "/dashboard/billing", label: "Billing", icon: CreditCard },
  { href: "/dashboard/account", label: "Account", icon: CircleUser },
];

const ADMIN_LINK = { href: "/dashboard/admin", label: "Admin", icon: ShieldCheck };

export function SidebarNav({ isAdmin = false }: { isAdmin?: boolean }) {
  const pathname = usePathname();
  const links = isAdmin ? [...LINKS, ADMIN_LINK] : LINKS;
  return (
    <nav className="flex gap-1 overflow-x-auto md:flex-col">
      {links.map(({ href, label, icon: Icon }) => {
        const active = href === "/dashboard" ? pathname === href : pathname.startsWith(href);
        return (
          <Link
            key={href}
            href={href}
            className={`flex shrink-0 items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
              active ? "bg-zinc-900 text-white" : "text-zinc-600 hover:bg-zinc-100 hover:text-zinc-900"
            }`}
          >
            <Icon className="h-4 w-4" aria-hidden />
            {label}
          </Link>
        );
      })}
    </nav>
  );
}
