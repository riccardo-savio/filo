import { useState } from "react";
import { PreSession } from "./pages/PreSession";
import { LiveSession } from "./pages/LiveSession";
import type { Session } from "./lib/types";

export default function App() {
  const [session, setSession] = useState<Session | null>(null);
  if (!session) return <PreSession onSessionCreated={setSession} />;
  return <LiveSession session={session} onExit={() => setSession(null)} />;
}
