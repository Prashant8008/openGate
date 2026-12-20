import {
  ArrowLeftRight,
  BookA,
  BookOpen,
  Briefcase,
  Building,
  Calculator,
  CalendarCheck,
  CalendarDays,
  CirclePlay,
  Clock,
  CloudSun,
  FileText,
  Globe,
  GraduationCap,
  IndianRupee,
  MapPin,
  Newspaper,
  Puzzle,
  Receipt,
  Rss,
  Search,
  Table,
  Target,
  type LucideIcon,
} from "lucide-react";

// Icon names used in skill.yaml (`icon:`). Unknown names fall back to a puzzle piece.
const ICONS: Record<string, LucideIcon> = {
  globe: Globe,
  "file-text": FileText,
  youtube: CirclePlay,
  "book-open": BookOpen,
  table: Table,
  receipt: Receipt,
  target: Target,
  "calendar-check": CalendarCheck,
  "indian-rupee": IndianRupee,
  clock: Clock,
  calculator: Calculator,
  "graduation-cap": GraduationCap,
  newspaper: Newspaper,
  rss: Rss,
  "calendar-days": CalendarDays,
  "book-a": BookA,
  "cloud-sun": CloudSun,
  "map-pin": MapPin,
  "arrow-left-right": ArrowLeftRight,
  search: Search,
  building: Building,
  briefcase: Briefcase,
  puzzle: Puzzle,
};

const TINTS: Record<string, string> = {
  research: "bg-sky-50 text-sky-700 ring-sky-200",
  utilities: "bg-amber-50 text-amber-700 ring-amber-200",
  finance: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  sales: "bg-rose-50 text-rose-700 ring-rose-200",
  productivity: "bg-indigo-50 text-indigo-700 ring-indigo-200",
  business: "bg-violet-50 text-violet-700 ring-violet-200",
};

export function SkillIcon({ icon, category, size = "md" }: { icon: string; category: string; size?: "sm" | "md" }) {
  const Icon = ICONS[icon] ?? Puzzle;
  const tint = TINTS[category] ?? "bg-violet-50 text-violet-700 ring-violet-200";
  const box = size === "sm" ? "h-7 w-7 rounded-md" : "h-10 w-10 rounded-lg";
  return (
    <span className={`inline-flex shrink-0 items-center justify-center ring-1 ring-inset ${tint} ${box}`}>
      <Icon className={size === "sm" ? "h-4 w-4" : "h-5 w-5"} aria-hidden />
    </span>
  );
}

export const ICON_NAMES = Object.keys(ICONS);
