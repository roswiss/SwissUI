import { useEffect, useRef, useState } from "react";
import { timeLabel } from "../lib/rui";

export interface ChatMessage {
  id: number;
  kind: "user" | "assistant" | "activity" | "live";
  text: string;
  time: Date;
  count?: number;
}

export function ChatPanel({ messages, onSend }: { messages: ChatMessage[]; onSend(text: string): void }) {
  const [text, setText] = useState("");
  const endRef = useRef<HTMLDivElement>(null);
  useEffect(() => { endRef.current?.scrollIntoView({ block: "end" }); }, [messages.length]);
  const send = () => { const t = text.trim(); if (!t) return; onSend(t); setText(""); };
  return (
    <aside className="chat">
      <h3>Chat</h3>
      <div className="msgs">
        {messages.map((m) => (
          <div key={m.id} className={"msg " + m.kind}>
            {m.kind === "activity" || m.kind === "live" ? <><span className="dot" /> <span>{m.text}{m.count ? ` (${m.count}×)` : ""}</span></> : <p>{m.text}</p>}
            <time>{timeLabel(m.time)}</time>
          </div>
        ))}
        <div ref={endRef} />
      </div>
      <div className="composer">
        <textarea
          value={text}
          placeholder="Describe your UI, e.g. a space shop with three categories"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }}
          rows={3}
        />
        <div className="composer-row">
          <span className="dim small">Use the MCP client to connect an agent</span>
          <button className="primary" onClick={send} disabled={!text.trim()}>Send</button>
        </div>
      </div>
    </aside>
  );
}
