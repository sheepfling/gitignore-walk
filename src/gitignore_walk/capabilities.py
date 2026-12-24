"""Policy capabilities and native client requirements, independent of installed software."""

from dataclasses import dataclass
from typing import Literal, TypeAlias

__all__ = ["BackendCapabilities", "ClientRequirement", "MembershipSupport"]

MembershipSupport: TypeAlias = Literal["optional", "intrinsic", "none"]


@dataclass(frozen=True, slots=True, kw_only=True)
class ClientRequirement:
    """A system command and the configuration options that use it.

    Attributes:
        command: Default executable name.
        option: Keyword accepting a custom executable path.
        product: Command-line software to install.
        purpose: Why this backend invokes the client.
        required: Whether default matching needs this client.
        features: Optional settings that can also invoke the client.
        network_features: Settings that can query a server.
    """

    command: str
    option: str
    product: str
    purpose: str
    required: bool = True
    features: tuple[str, ...] = ()
    network_features: tuple[str, ...] = ()

    @property
    def remedy(self) -> str:
        """Explain how to supply this executable without installing Python extras."""
        return (
            f"Install {self.product} to provide '{self.command}' on PATH "
            f"or set {self.option} to its absolute path in PolicyRuntime."
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class BackendCapabilities:
    """Behavior supported by a backend, independent of one workspace or query.

    Matching identifies the rule evaluator. Configuration describes native setting
    discovery. Provenance is the most detailed source normally available. Individual
    rules can provide less. Case matching describes the default or controlling layer.
    """

    scheme: str
    matching: Literal["local", "native"] = "local"
    configuration: Literal["none", "optional", "automatic"]
    case_matching: Literal["sensitive", "configurable", "workspace", "native", "pattern"]
    provenance: Literal["line", "property", "setting", "candidate", "boolean"]
    workspace_required: bool
    experimental: bool = True
    membership: MembershipSupport = "optional"
    client: ClientRequirement | None = None
    configuration_client: ClientRequirement | None = None

    @property
    def clients(self) -> tuple[ClientRequirement, ...]:
        """Include optional clients even when default evaluation is entirely local."""
        return tuple(c for c in (self.client, self.configuration_client) if c is not None)
