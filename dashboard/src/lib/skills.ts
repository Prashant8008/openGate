import "server-only";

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
};

/** Skill catalog straight from the gateway's GET /skills (its skill.yaml files),
 *  so a new skill folder shows up on the dashboard with no frontend change. */
export async function getSkillCatalog(): Promise<{ skills: Skill[]; error: string | null }> {
  const base = process.env.GATEWAY_URL ?? "http://127.0.0.1:8080";
  try {
    const res = await fetch(`${base}/skills`, { cache: "no-store", signal: AbortSignal.timeout(5000) });
    if (!res.ok) return { skills: [], error: `The gateway answered HTTP ${res.status}.` };
    const data = (await res.json()) as { skills: Skill[] };
    return { skills: data.skills, error: null };
  } catch {
    return { skills: [], error: `Can't reach the gateway at ${base}. Is it running?` };
  }
}

