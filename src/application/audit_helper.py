import logging
from src.domain.entities import ActorContext, AuditEntry
from src.domain.ports import IStorageRepository

logger = logging.getLogger(__name__)


def record_audit_entry(
    repo: IStorageRepository,
    actor: ActorContext,
    action: str,
    target: str = "",
    detail: str = "",
) -> None:
    """Registra una entrada de auditoría en el repositorio sin interrumpir el flujo principal."""
    try:
        repo.save_audit_entry(
            AuditEntry(
                actor_user_id=actor.user_id,
                actor_username=actor.username,
                actor_role=actor.role.value,
                action=action,
                target=target,
                detail=detail,
            )
        )
    except Exception as exc:
        logger.warning("No se pudo guardar registro de auditoría (%s): %s", action, exc)
