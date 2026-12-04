import { useState } from "react";

export function AgentBar() {
  const [open, setOpen] = useState(false);
  return (
    <div className={`agent${open ? " open" : ""}`}>
      <button className="agent-bar" onClick={() => setOpen(!open)} aria-expanded={open}>
        <span className="agent-ic">✦</span>
        <b>Agent</b>
        <span className="soon">coming soon</span>
        <span className="agent-ph">Ask about this plant — “what happens if pump B trips?”</span>
        <span className="chev">{open ? "▾" : "▴"}</span>
      </button>
      <div className="agent-body">
        <p>The plant agent will answer questions on the twin, run what-if scenarios on the simulation and draft MOC notes.
          It is not connected in this build.</p>
        <div className="agent-input"><input disabled placeholder="Not connected yet" /><button disabled>Send</button></div>
      </div>
    </div>
  );
}
