class DomainError(Exception):
    """Excepción base de la capa de Dominio."""


class ValidationError(DomainError, ValueError):
    """Error de dominio cuando los datos de entrada violan invariantes del negocio."""


class NotFoundError(DomainError, ValueError):
    """Error de dominio cuando una entidad solicitada no existe."""


class ConflictError(DomainError, ValueError):
    """Error de dominio cuando una operación entra en conflicto con el estado existente."""


class AuthenticationError(DomainError, ValueError):
    """Error de dominio cuando las credenciales o el token de sesión son inválidos."""


class AuthorizationError(DomainError, PermissionError):
    """Error de dominio cuando el actor no posee el permiso o propiedad sobre el recurso."""
