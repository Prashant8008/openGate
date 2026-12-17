import { redirect } from "next/navigation";

// The proxy already sends "/" to /dashboard or /login; this is a fallback.
export default function Home() {
  redirect("/dashboard");
}
