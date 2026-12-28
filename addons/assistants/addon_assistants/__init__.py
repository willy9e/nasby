"""Assistants: Claude or another AI app on a computer of the owner's connects to Nasby over MCP, and looks and suggests.
It searches, reads the text of files, sees what's coming up and puts suggestions into Review. It changes nothing."""
from pathlib import Path

from onenas.addons import Addon

from . import assistants, mcp

ADDON = Addon(
    id="assistants",
    routers=[assistants.router, mcp.router],
    schema=Path(__file__).with_name("schema.sql"),
    tables=["assistant_suggestions", "assistant_reads", "assistants"],
    # Taken off, or added again: no key from before works any more
    hooks={"worker": assistants.worker, "removed": assistants.turn_off_all, "installed": assistants.turn_off_all},
)
