from typing import Dict, List, Optional
from src.domain.entities import AccountSummary, ActorContext, AuditEntry, PlayerAccount
from src.domain.ports import IStorageRepository
from src.domain.rbac import AuthorizationError, Permission


class AccountService:
    """Caso de Uso / Servicio de Aplicación para gestionar las cuentas de jugador.
    Aplica permisos RBAC (ADMIN / PLAYER) y aislamiento estricto por propietario (owner_user_id):
    - ADMIN puede ver y gestionar todas las cuentas.
    - PLAYER solo puede ver, crear, editar, exportar y eliminar sus propias cuentas PID.
    """

    DEFAULT_INITIAL_PID = "4406E06539DD4EB1B8764B08A675A43F"

    def __init__(self, repo: IStorageRepository, default_pid: Optional[str] = None) -> None:
        self.repo = repo
        self.default_pid = (default_pid or self.DEFAULT_INITIAL_PID).strip().upper()
        self._ensure_initial_account()

    @staticmethod
    def _resolve_actor(actor: Optional[ActorContext]) -> ActorContext:
        return actor if actor is not None else ActorContext.system_admin()

    def _audit(self, actor: ActorContext, action: str, target: str, detail: str = "") -> None:
        try:
            self.repo.save_audit_entry(
                AuditEntry(
                    actor_user_id=actor.user_id,
                    actor_username=actor.username,
                    actor_role=actor.role.value,
                    action=action,
                    target=target,
                    detail=detail,
                )
            )
        except Exception:
            pass

    def _ensure_initial_account(self) -> None:
        """Si la base de datos está vacía, registra automáticamente la cuenta principal inicial del ADMIN."""
        accounts = self.repo.get_accounts(only_active=False)
        if not accounts and self.default_pid:
            initial = PlayerAccount(
                pid=self.default_pid,
                alias="Cuenta Principal",
                lang_cd="ES_ES",
                game_code="sololv",
                is_active=True,
                notes="Cuenta principal configurada por defecto",
                owner_user_id=1,
            )
            self.repo.save_account(initial)

    def list_accounts(self, only_active: bool = False, actor: Optional[ActorContext] = None) -> List[PlayerAccount]:
        resolved = self._resolve_actor(actor)
        resolved.require_permission(Permission.ACCOUNTS_READ)
        owner_id = None if resolved.is_admin else resolved.user_id
        return self.repo.get_accounts(only_active=only_active, owner_user_id=owner_id)

    def list_account_summaries(self, actor: Optional[ActorContext] = None) -> List[AccountSummary]:
        """Devuelve las cuentas permitidas para el actor enriquecidas con sus estadísticas."""
        resolved = self._resolve_actor(actor)
        resolved.require_permission(Permission.ACCOUNTS_READ)
        owner_id = None if resolved.is_admin else resolved.user_id
        return self.repo.get_account_summaries(owner_user_id=owner_id)

    def upsert_account(
        self,
        pid: str,
        alias: str = "Cuenta SLA",
        lang_cd: str = "ES_ES",
        is_active: bool = True,
        notes: str = "",
        actor: Optional[ActorContext] = None,
    ) -> PlayerAccount:
        resolved = self._resolve_actor(actor)
        resolved.require_permission(Permission.ACCOUNTS_WRITE)

        clean_pid = (pid or "").strip().upper()
        if not PlayerAccount.validate_pid_format(clean_pid):
            raise ValueError(
                "Formato de PID inválido. El Member ID de Netmarble debe tener 32 caracteres "
                "hexadecimales (0-9, A-F) copiados de Ajustes > Cuenta dentro del juego."
            )

        existing = self.repo.get_account_by_pid(clean_pid)
        if existing and not resolved.can_access_account(existing):
            raise AuthorizationError("No tienes permiso para modificar un PID que pertenece a otro jugador.")

        valid_lang = PlayerAccount.validate_language(lang_cd)
        owner_id = existing.owner_user_id if existing else resolved.user_id
        account = PlayerAccount(
            pid=clean_pid,
            alias=(alias or "").strip() or f"Cuenta {clean_pid[:6]}",
            lang_cd=valid_lang,
            game_code="sololv",
            is_active=is_active,
            notes=(notes or "").strip(),
            owner_user_id=owner_id,
        )
        saved = self.repo.save_account(account)
        self._audit(resolved, "ACCOUNT_UPSERT", clean_pid, f"Alias: {saved.alias}")
        return saved

    def update_account(
        self,
        account_id: int,
        pid: str,
        alias: str,
        lang_cd: str = "ES_ES",
        is_active: bool = True,
        notes: str = "",
        actor: Optional[ActorContext] = None,
    ) -> PlayerAccount:
        resolved = self._resolve_actor(actor)
        resolved.require_permission(Permission.ACCOUNTS_WRITE)

        clean_pid = (pid or "").strip().upper()
        if not PlayerAccount.validate_pid_format(clean_pid):
            raise ValueError(
                "Formato de PID inválido. El Member ID de Netmarble debe tener 32 caracteres hexadecimales."
            )
        existing = self.repo.get_account_by_id(account_id)
        if not existing:
            raise ValueError(f"No existe una cuenta con ID {account_id}.")
        if not resolved.can_access_account(existing):
            raise AuthorizationError("No tienes permiso para editar una cuenta que pertenece a otro jugador.")

        # Verificar que el nuevo PID no colisione con otra cuenta distinta
        other = self.repo.get_account_by_pid(clean_pid)
        if other and other.id != existing.id:
            raise ValueError(f"Ya existe otra cuenta registrada con el PID {clean_pid}.")

        updated_entity = PlayerAccount(
            id=account_id,
            pid=clean_pid,
            alias=(alias or "").strip() or existing.alias,
            lang_cd=PlayerAccount.validate_language(lang_cd),
            game_code="sololv",
            is_active=is_active,
            notes=(notes or "").strip(),
            owner_user_id=existing.owner_user_id,
            created_at=existing.created_at,
        )
        result = self.repo.update_account_by_id(account_id, updated_entity)
        if not result:
            raise ValueError("No se pudo actualizar la cuenta.")
        self._audit(resolved, "ACCOUNT_UPDATE", clean_pid, f"ID={account_id}, Alias={result.alias}")
        return result

    def set_account_active(self, pid: str, is_active: bool, actor: Optional[ActorContext] = None) -> bool:
        resolved = self._resolve_actor(actor)
        resolved.require_permission(Permission.ACCOUNTS_WRITE)
        existing = self.repo.get_account_by_pid(pid)
        if not existing:
            return False
        if not resolved.can_access_account(existing):
            raise AuthorizationError("No tienes permiso para pausar/activar la cuenta de otro jugador.")
        ok = self.repo.toggle_account(pid, is_active)
        if ok:
            self._audit(resolved, "ACCOUNT_TOGGLE", existing.pid, "Activa" if is_active else "Pausada")
        return ok

    def remove_account(self, pid: str, delete_history: bool = False, actor: Optional[ActorContext] = None) -> bool:
        resolved = self._resolve_actor(actor)
        resolved.require_permission(Permission.ACCOUNTS_DELETE)
        existing = self.repo.get_account_by_pid(pid)
        if not existing:
            return False
        if not resolved.can_access_account(existing):
            raise AuthorizationError("No tienes permiso para eliminar la cuenta de otro jugador.")
        ok = self.repo.delete_account(pid, delete_history=delete_history)
        if ok:
            self._audit(resolved, "ACCOUNT_DELETE", existing.pid, f"delete_history={delete_history}")
        return ok

    def reset_account_errors(self, pid: str, actor: Optional[ActorContext] = None) -> int:
        """Limpia estados ERROR / RATE_LIMITED / INVALID_PID del historial de una cuenta."""
        resolved = self._resolve_actor(actor)
        resolved.require_permission(Permission.ACCOUNTS_WRITE)
        existing = self.repo.get_account_by_pid(pid)
        if not existing:
            return 0
        if not resolved.can_access_account(existing):
            raise AuthorizationError("No tienes permiso para limpiar errores de la cuenta de otro jugador.")
        return self.repo.clear_account_errors(pid)

    def export_accounts_payload(self, actor: Optional[ActorContext] = None) -> Dict:
        """Exporta las cuentas del actor (o todas si es ADMIN) en formato JSON portátil."""
        resolved = self._resolve_actor(actor)
        resolved.require_permission(Permission.ACCOUNTS_EXPORT)
        owner_id = None if resolved.is_admin else resolved.user_id
        accounts = self.repo.get_accounts(only_active=False, owner_user_id=owner_id)
        return {
            "version": "1.0",
            "game_code": "sololv",
            "count": len(accounts),
            "accounts": [
                {
                    "pid": a.pid,
                    "alias": a.alias,
                    "lang_cd": a.lang_cd,
                    "is_active": a.is_active,
                    "notes": a.notes,
                }
                for a in accounts
            ],
        }

    def import_accounts_payload(self, items: List[Dict], actor: Optional[ActorContext] = None) -> Dict[str, int]:
        """Importa cuentas asignándolas al usuario autenticado y validando cada PID."""
        resolved = self._resolve_actor(actor)
        resolved.require_permission(Permission.ACCOUNTS_WRITE)
        imported = 0
        skipped = 0
        for item in items:
            raw_pid = str(item.get("pid") or "").strip().upper()
            if not PlayerAccount.validate_pid_format(raw_pid):
                skipped += 1
                continue
            try:
                self.upsert_account(
                    pid=raw_pid,
                    alias=str(item.get("alias") or f"Cuenta {raw_pid[:6]}"),
                    lang_cd=str(item.get("lang_cd") or "ES_ES"),
                    is_active=bool(item.get("is_active", True)),
                    notes=str(item.get("notes") or ""),
                    actor=resolved,
                )
                imported += 1
            except AuthorizationError:
                skipped += 1
        return {"imported": imported, "skipped": skipped}
