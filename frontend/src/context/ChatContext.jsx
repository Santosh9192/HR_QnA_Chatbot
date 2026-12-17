import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useRef,
  useState,
} from "react";

import { askQuestion } from "../services/api.js";

const ChatContext = createContext(null);

function makeId() {
  if (typeof crypto !== "undefined" && crypto.randomUUID) {
    return crypto.randomUUID();
  }
  return `${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

export function ChatProvider({ children }) {
  const [messages, setMessages] = useState([]);
  const [sending, setSending] = useState(false);
  const sendingRef = useRef(false);

  const send = useCallback(async (text) => {
    const value = String(text || "").trim();
    if (!value || sendingRef.current) return;

    sendingRef.current = true;
    setSending(true);
    setMessages((current) => [
      ...current,
      { id: makeId(), role: "user", content: value },
    ]);

    try {
      const response = await askQuestion(value);
      setMessages((current) => [
        ...current,
        { id: makeId(), role: "assistant", response, question: value },
      ]);
    } catch (error) {
      setMessages((current) => [
        ...current,
        {
          id: makeId(),
          role: "assistant",
          error:
            error.message ||
            "The assistant could not answer. Check the backend and try again.",
          question: value,
        },
      ]);
    } finally {
      sendingRef.current = false;
      setSending(false);
    }
  }, []);

  const clear = useCallback(() => {
    if (sendingRef.current) return;
    setMessages([]);
  }, []);

  const value = useMemo(
    () => ({ messages, sending, send, clear }),
    [messages, sending, send, clear]
  );

  return <ChatContext.Provider value={value}>{children}</ChatContext.Provider>;
}

export function useChat() {
  const context = useContext(ChatContext);
  if (!context) {
    throw new Error("useChat must be used inside ChatProvider.");
  }
  return context;
}
