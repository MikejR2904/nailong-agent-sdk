# Copyright (c) 2026 David Michael Indraputra

"""A second writer for model calls: a gateway that holds the provider key and keeps its own ledger.

The harness records what it says it sent and received. A gateway on the path to the provider, run
under another account, writes the same calls down itself, signed with a key the harness never
has. Comparing the two shows a call the harness left out, one it invented and one it altered.
"""

from __future__ import annotations

from .client import ModelGatewayReader as ModelGatewayReader
from .ledger import GatewayEntry as GatewayEntry
from .ledger import GatewayLedger as GatewayLedger
from .ledger import GatewayRun as GatewayRun
from .ledger import entries_problem as entries_problem
from .protocol import is_generation as is_generation
from .server import ModelGateway as ModelGateway
from .server import Upstream as Upstream
