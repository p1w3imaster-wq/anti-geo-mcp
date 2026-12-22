"""Extension point for cryptographically verified facts (v0.3).

v0.1 defines only the seam: a provider is asked for facts before the report is built and
whatever it returns is passed through. The document format, signature checks and trust policy
belong to v0.3 and are deliberately absent.
"""

from __future__ import annotations

from typing import Protocol

from .models import VerifiedFact


class FactsProvider(Protocol):
    async def facts_for(self, entity: str) -> list[VerifiedFact]:
        """Return only facts whose proof this provider has already verified."""
        ...


class NoFacts:
    async def facts_for(self, entity: str) -> list[VerifiedFact]:
        return []
