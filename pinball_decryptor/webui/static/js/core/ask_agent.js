// Asking the user's own AI agent from elsewhere in the app (PAD-2632): the tips, an error box, the help menu.
// The agent panel itself is ../agent_panel.js; its Python half keeps the question until an agent is picked.
import { useNs } from "./store.js";
import { call } from "./rpc.js";

/** Open the agent panel and ask *text* there ("" just opens it). */
export const askAgent = (text) => call("agentpanel.ask", text || "");

/** Is there an agent panel to ask? Not once the user has hidden the robot button. */
export const useAgentAsk = () => !!useNs("agentpanel").enabled;
