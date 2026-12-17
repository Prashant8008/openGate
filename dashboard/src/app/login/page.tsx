import { Logo } from "@/components/logo";
import { AuthForm } from "./auth-form";

export default async function LoginPage({ searchParams }: PageProps<"/login">) {
  const params = await searchParams;
  const mode = params.mode === "signup" ? "signup" : "login";
  const linkError = params.error === "link";

  return (
    <main className="flex min-h-screen items-center justify-center bg-zinc-50 px-4">
      <div className="w-full max-w-sm">
        <div className="mb-8 flex flex-col items-center gap-3 text-center">
          <Logo />
          <h1 className="text-xl font-semibold text-zinc-900">
            {mode === "login" ? "Log in to openGate" : "Create your openGate account"}
          </h1>
          <p className="text-sm text-zinc-600">
            One MCP URL, one API key, every skill you switch on.
            {mode === "signup" && " New accounts start with 100 free credits."}
          </p>
        </div>
        <div className="rounded-2xl border border-zinc-200 bg-white p-6 shadow-sm">
          {linkError && (
            <p className="mb-4 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">
              That confirmation link is invalid or expired. Log in, or sign up again.
            </p>
          )}
          <AuthForm key={mode} mode={mode} />
        </div>
      </div>
    </main>
  );
}
