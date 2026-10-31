"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { loadMe } from "@/lib/api";

export default function Home() {
  const router = useRouter();
  useEffect(() => {
    loadMe()
      .then((me) => router.replace(me ? "/upload" : "/login"))
      .catch(() => router.replace("/login"));
  }, [router]);
  return <p className="p-6 text-sm text-zinc-500">Loading…</p>;
}
