"""Domain enumerations for user roles, ticket statuses, and ticket priorities."""

from enum import StrEnum


class UserRole(StrEnum):
    """Access roles used by RBAC authorization."""

    REPORTER = "REPORTER"
    TECHNICIAN = "TECHNICIAN"
    ADMIN = "ADMIN"


class TicketStatus(StrEnum):
    """Lifecycle states of a service desk ticket."""

    NEW = "NEW"
    IN_PROGRESS = "IN_PROGRESS"
    RESOLVED_BY_AI = "RESOLVED_BY_AI"
    RESOLVED = "RESOLVED"
    CLOSED = "CLOSED"


class TicketPriority(StrEnum):
    """Priority levels assigned by AI classification or technicians."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"
