import { useSyncExternalStore } from "react";
import { ChatPage } from "./components/ChatPage";
import { SourcesPage } from "./components/SourcesPage";
import { useChat } from "./messaging";

function subscribeToHash(onChange: () => void): () => void {
  window.addEventListener("hashchange", onChange);
  return () => window.removeEventListener("hashchange", onChange);
}

/** Two pages, chosen by the URL's hash, so links and the Back button work without a router. */
export function App() {
  const hash = useSyncExternalStore(subscribeToHash, () => window.location.hash);
  // Held here rather than in ChatPage, so visiting the other page doesn't cancel
  // a question that is still being answered.
  const chat = useChat();

  return hash === "#/sources" ? <SourcesPage /> : <ChatPage chat={chat} />;
}
