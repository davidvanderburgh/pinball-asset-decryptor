"""The Connect an AI agent window (PAD-2625; ``shellx`` service).

``agent_link`` is the way in and says which agents are there now, ``agent_setup`` adds PAD to an agent's own list.
"""

from . import agent_link, agent_setup
from .rpc import RpcError, rpc


class AgentMixin:
    """Mixed into ``ShellExtras``."""

    @rpc(loop=False)
    def agent_status(self):
        """``{on, connected}``: may agents control PAD, and the names of those connected now."""
        on = bool(self.agent_access_var.get())
        return {"on": on, "connected": agent_link.connected() if on else []}

    @rpc(loop=False)
    def agent_list(self):
        """The agents PAD can add itself to, the ones on this PC first."""
        return agent_setup.agents()

    @rpc(loop=False)
    def agent_added(self, key):
        """Is PAD in *key*'s list: "" no, "old" from another PAD folder, "yes"."""
        return agent_setup.added(key) if key in agent_setup.AGENTS else ""

    @rpc
    def agent_access(self, on):
        """Let AI agents control PAD, on or off."""
        if bool(on) != bool(self.agent_access_var.get()):
            self._set_agent_access(bool(on))
        return bool(self.agent_access_var.get())

    @rpc(loop=False)
    def agent_add(self, key):
        """Add PAD to *key*'s MCP servers; returns what to do next."""
        try:
            return agent_setup.add(key)
        except agent_setup.SetupError as e:
            raise RpcError(str(e))

    @rpc(loop=False)
    def agent_remove(self, key):
        """Take PAD out of *key*'s MCP servers."""
        try:
            agent_setup.remove(key)
        except agent_setup.SetupError as e:
            raise RpcError(str(e))
        return True
