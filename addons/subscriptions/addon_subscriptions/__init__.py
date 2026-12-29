"""Subscriptions: recurring charges from documents and bank exports, with yearly cost, price rises and trials."""
from pathlib import Path

from nasby.addons import Addon

from . import subscriptions

ADDON = Addon(
    id="subscriptions",
    routers=[subscriptions.router],
    schema=Path(__file__).with_name("schema.sql"),
    tables=["subscription_marks"],
    hooks={"coming_up": subscriptions.coming_up},
)
