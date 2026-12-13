class AgentError(Exception):
    """An agent failure with a code and a message suitable for RunOutcome."""

    code: str


class ProviderError(AgentError):
    code = "PROVIDER_ERROR"


class ProviderTimeout(AgentError):
    code = "PROVIDER_TIMEOUT"


class SchemaError(AgentError):
    code = "SCHEMA_ERROR"
