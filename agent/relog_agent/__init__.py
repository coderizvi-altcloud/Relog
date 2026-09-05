"""relog-agent: ship log lines from any project to the Relog API.

Public SDK surface:

    from relog_agent import AgentConfig, RelogAgent, discover_logs

    cfg = AgentConfig(
        log_paths=["logs/app.log"],
        url="https://relog.example.com",
        api_key="relog_...",
    )
    RelogAgent(cfg).run()
"""

from .agent import LocalBackend, RelogAgent, ShipBackend, create_agent
from .analyzer import LocalAnalyzer
from .config import AgentConfig
from .discovery import discover_logs
from .exceptions import AuthenticationError, RelogError, ShippingError
from .shipper import Shipper

__all__ = [
    "AgentConfig",
    "RelogAgent",
    "Shipper",
    "LocalAnalyzer",
    "LocalBackend",
    "ShipBackend",
    "create_agent",
    "discover_logs",
    "AuthenticationError",
    "RelogError",
    "ShippingError",
]

__version__ = "0.1.0"