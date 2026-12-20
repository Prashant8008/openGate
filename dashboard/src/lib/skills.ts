import "server-only";
import { wakeFetch } from "@/lib/wake-fetch";

export type ToolDetail = { name: string; description: string; parameters: string[] };

export type Skill = {
  slug: string;
  name: string;
  category: string;
  description: string;
  credit_cost: number;
  required_oauth: string[];
  timeout_seconds: number;
  icon: string;
  tools: string[];
  tool_details?: ToolDetail[];
  /** Community skills (published by users from GitHub, hosted by their creator). */
  community?: boolean;
  author?: string;
  repo_url?: string;
};

/** Skill catalog straight from the gateway's GET /skills (its skill.yaml files),
 *  so a new skill folder shows up on the dashboard with no frontend change. */
export type PlannedSkill = Pick<Skill, "slug" | "name" | "category" | "description" | "icon" | "credit_cost">;

type Catalog = { skills: Skill[]; community: Skill[]; comingSoon: PlannedSkill[]; error: string | null };

/** `budgetMs`: how long to wait for a sleeping gateway. The public landing page passes a
 *  short one so visitors (and the build) never hang on a cold start. */
export async function getSkillCatalog(budgetMs = 90_000): Promise<Catalog> {
  const base = process.env.GATEWAY_URL ?? "http://127.0.0.1:8080";
  try {
    const res = await wakeFetch(`${base}/skills`, { cache: "no-store" }, budgetMs);
    if (!res.ok) return { skills: [], community: [], comingSoon: [], error: `The gateway answered HTTP ${res.status}.` };
    const data = (await res.json()) as { skills: Skill[]; community?: Skill[]; coming_soon?: PlannedSkill[] };
    return { skills: data.skills, community: data.community ?? [], comingSoon: data.coming_soon ?? [], error: null };
  } catch {
    return { skills: [], community: [], comingSoon: [], error: `Can't reach the gateway at ${base}. It may still be waking up: reload in a minute.` };
  }
}

