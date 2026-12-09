import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { api, type Capabilities } from "./api";

const CapsContext = createContext<Capabilities | null>(null);

export function CapsProvider({ children }: { children: ReactNode }) {
  const [caps, setCaps] = useState<Capabilities | null>(null);
  useEffect(() => {
    api.capabilities().then(setCaps).catch(() => setCaps(null));
  }, []);
  return <CapsContext.Provider value={caps}>{children}</CapsContext.Provider>;
}

export const useCaps = () => useContext(CapsContext);
