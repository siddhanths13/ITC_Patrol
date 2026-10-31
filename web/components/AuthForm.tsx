"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, ApiError, Me, setCsrf } from "@/lib/api";

export function AuthForm({ mode }: { mode: "login" | "signup" }) {
  const router = useRouter();
  const signup = mode === "signup";
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const body: Record<string, string> = {
      email: String(f.get("email")).trim(),
      password: String(f.get("password")),
    };
    if (signup) body.gstin = String(f.get("gstin")).trim().toUpperCase();
    setBusy(true);
    setError("");
    try {
      const me = await api<Me>(`/api/auth/${mode}`, { method: "POST", json: body });
      setCsrf(me.csrf_token);
      router.replace("/upload");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reach the server.");
    } finally {
      setBusy(false);
    }
  }

  const input =
    "w-full rounded-lg border border-zinc-300 bg-white px-3 py-2.5 text-base text-zinc-900 outline-none focus:border-emerald-600 focus:ring-2 focus:ring-emerald-600/20 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-50";

  return (
    <main className="mx-auto flex w-full max-w-sm flex-1 flex-col justify-center px-4 py-10">
      <h1 className="text-2xl font-semibold tracking-tight">{signup ? "Create your account" : "Welcome back"}</h1>
      <p className="mt-1 text-sm text-zinc-600 dark:text-zinc-400">GST Credit Guardian</p>
      <form onSubmit={onSubmit} className="mt-6 space-y-4" noValidate>
        <label className="block text-sm font-medium">
          Email
          <input name="email" type="email" required autoComplete="email" className={`${input} mt-1`} />
        </label>
        <label className="block text-sm font-medium">
          Password
          <input
            name="password"
            type="password"
            required
            minLength={signup ? 8 : undefined}
            autoComplete={signup ? "new-password" : "current-password"}
            className={`${input} mt-1`}
          />
          {signup && <span className="mt-1 block text-xs font-normal text-zinc-500">At least 8 characters.</span>}
        </label>
        {signup && (
          <label className="block text-sm font-medium">
            Shop GSTIN
            <input
              name="gstin"
              required
              maxLength={15}
              autoCapitalize="characters"
              spellCheck={false}
              placeholder="27AAPFU0939F1ZV"
              className={`${input} mt-1 font-mono uppercase`}
            />
          </label>
        )}
        {error && (
          <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-800 dark:bg-red-950 dark:text-red-200">
            {error}
          </p>
        )}
        <button
          disabled={busy}
          className="w-full rounded-lg bg-emerald-700 px-4 py-2.5 font-medium text-white hover:bg-emerald-800 disabled:opacity-60"
        >
          {busy ? "Please wait…" : signup ? "Sign up" : "Log in"}
        </button>
      </form>
      <p className="mt-6 text-sm text-zinc-600 dark:text-zinc-400">
        {signup ? "Already have an account? " : "New here? "}
        <Link href={signup ? "/login" : "/signup"} className="font-medium text-emerald-700 underline dark:text-emerald-400">
          {signup ? "Log in" : "Create an account"}
        </Link>
      </p>
    </main>
  );
}
