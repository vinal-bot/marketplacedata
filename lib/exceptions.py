"""Application-specific exceptions."""


class ServiceError(Exception):
    """Base class for all service errors."""


class DatabaseUnavailableError(ServiceError):
    """Raised when the Oracle database cannot be reached."""


class InvalidTableNameError(ServiceError):
    """Raised when a supplied table or view name is not an Oracle-safe identifier."""


class TableNotFoundError(ServiceError):
    """Raised when a table or view has no visible columns."""


class InvalidQueryError(ServiceError):
    """Raised when a supplied SQL query is not a safe read-only statement."""


class QueryExecutionError(ServiceError):
    """Raised when a validated query fails to execute against the database."""
