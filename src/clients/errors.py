class ModelError(Exception):
    """Base exception for all model errors."""


class ModelMissingKeyError(ModelError):
    pass


class ModelTimeoutError(ModelError):
    pass


class ModelRateLimitError(ModelError):
    pass


class ModelProviderError(ModelError):
    pass


class ModelNetworkError(ModelError):
    pass


class ModelInvalidOutputError(ModelError):
    pass
