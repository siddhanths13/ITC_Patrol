"use client";

import { useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useState } from "react";
import { loadMe, Me } from "@/lib/api";

const MeContext = createContext<{ me: Me; setMe: (m: Me) => void } | null>(null);
export const useMe = () => {
  const ctx = useContext(MeContext);
  if (!ctx) throw new Error("useMe outside RequireAuth");
  return ctx;
};

export function RequireAuth({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const [me, setMe] = useState<Me | null>(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    loadMe()
      .then((m) => (m ? setMe(m) : router.replace("/login")))
      .catch(() => setError(true));
  }, [router]);

  if (error) return <p className="p-6 text-sm">Could not reach the server. Please refresh.</p>;
  if (!me) return <p className="p-6 text-sm text-zinc-500">Loading…</p>;
  return <MeContext.Provider value={{ me, setMe }}>{children}</MeContext.Provider>;
}
