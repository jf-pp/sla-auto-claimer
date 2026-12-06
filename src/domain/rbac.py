from enum import Enum
from typing import Dict, FrozenSet


class Role(str, Enum):
    """Roles de usuario del sistema (Permission-Based RBAC).
    Inicia con ADMIN y PLAYER, diseñado para agregar más roles sin tocar la lógica de negocio.
    """
    ADMIN = "ADMIN"
    PLAYER = "PLAYER"


class Permission(str, Enum):
    """Permisos atómicos con nomenclatura estándar recurso:acción."""
    DASHBOARD_READ = "dashboard:read"
    HISTORY_READ = "history:read"
    ACCOUNTS_READ = "accounts:read"
    ACCOUNTS_WRITE = "accounts:write"
    ACCOUNTS_DELETE = "accounts:delete"
    ACCOUNTS_EXPORT = "accounts:export"
    CLAIMS_EXECUTE = "claims:execute"
    SCHEDULER_MANAGE = "scheduler:manage"
    USERS_MANAGE = "users:manage"
    AUDIT_READ = "audit:read"


ROLE_PERMISSIONS: Dict[Role, FrozenSet[Permission]] = {
    Role.ADMIN: frozenset(Permission),
    Role.PLAYER: frozenset(
        {
            Permission.DASHBOARD_READ,
            Permission.HISTORY_READ,
            Permission.ACCOUNTS_READ,
            Permission.ACCOUNTS_WRITE,
            Permission.ACCOUNTS_DELETE,
            Permission.ACCOUNTS_EXPORT,
            Permission.CLAIMS_EXECUTE,
        }
    ),
}


class AuthenticationError(ValueError):
    """Error de dominio cuando las credenciales o el token de sesión son inválidos."""
    pass


class AuthorizationError(PermissionError):
    """Error de dominio cuando el actor no posee el permiso o propiedad sobre el recurso."""
    pass
