import logging
import re
from typing import Dict, List, Optional
from src.domain.entities import ActorContext, AuditEntry, User
from src.domain.ports import IPasswordHasher, IStorageRepository, ITokenProvider
from src.domain.rbac import (
    AuthenticationError,
    AuthorizationError,
    Permission,
    ROLE_PERMISSIONS,
    Role,
)

logger = logging.getLogger(__name__)


class AuthService:
    """Caso de Uso / Servicio de Aplicación para Autenticación (AuthN),
    Autorización (RBAC ADMIN/PLAYER), gestión de usuarios y auditoría.
    """

    USERNAME_RE = re.compile(r"^[a-zA-Z0-9_.-]{3,32}$")

    def __init__(
        self,
        repo: IStorageRepository,
        password_hasher: IPasswordHasher,
        token_provider: ITokenProvider,
        default_admin_username: str = "admin",
        default_admin_password: str = "admin123",
        token_ttl_seconds: int = 86400,
    ) -> None:
        self.repo = repo
        self.password_hasher = password_hasher
        self.token_provider = token_provider
        self.default_admin_username = (default_admin_username or "admin").strip()
        self.default_admin_password = default_admin_password or "admin123"
        self.token_ttl_seconds = max(300, int(token_ttl_seconds))
        self._ensure_initial_admin()

    def _ensure_initial_admin(self) -> None:
        """Crea el usuario ADMIN inicial si la tabla de usuarios está vacía."""
        users = self.repo.get_users()
        if not users:
            pw_hash = self.password_hasher.hash_password(self.default_admin_password)
            admin = User(
                username=self.default_admin_username,
                password_hash=pw_hash,
                role=Role.ADMIN,
                is_active=True,
            )
            self.repo.create_user(admin)
            if self.default_admin_password == "admin123":
                logger.warning(
                    "Usuario ADMIN inicial creado con contraseña por defecto. "
                    "Cámbiala desde el panel o configurando SLA_ADMIN_PASSWORD en .env."
                )

    def get_default_local_admin_actor(self) -> ActorContext:
        """Devuelve el contexto ADMIN inicial para CLI local o cuando SLA_AUTH_ENABLED=false."""
        users = self.repo.get_users()
        admin = next((u for u in users if u.role == Role.ADMIN and u.is_active), None)
        if admin and admin.id is not None:
            return self._user_to_actor(admin)
        return ActorContext.system_admin()

    @staticmethod
    def _user_to_actor(user: User) -> ActorContext:
        return ActorContext(
            user_id=user.id or 1,
            username=user.username,
            role=user.role,
            permissions=ROLE_PERMISSIONS.get(user.role, frozenset()),
        )

    @staticmethod
    def sanitize_user(user: User) -> Dict:
        return {
            "id": user.id,
            "username": user.username,
            "role": user.role.value,
            "is_active": user.is_active,
            "created_at": user.created_at,
        }

    def record_audit(self, actor: ActorContext, action: str, target: str = "", detail: str = "") -> None:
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
        except Exception as exc:
            logger.warning("No se pudo guardar registro de auditoría: %s", exc)

    def login(self, username: str, password: str) -> Dict:
        clean_user = (username or "").strip()
        user = self.repo.get_user_by_username(clean_user)
        if not user or not self.password_hasher.verify_password(password or "", user.password_hash):
            raise AuthenticationError("Usuario o contraseña incorrectos.")
        if not user.is_active:
            raise AuthenticationError("Esta cuenta de usuario se encuentra desactivada.")

        actor = self._user_to_actor(user)
        token = self.token_provider.create_token(
            {
                "sub": str(actor.user_id),
                "username": actor.username,
                "role": actor.role.value,
            },
            ttl_seconds=self.token_ttl_seconds,
        )
        self.record_audit(actor, action="AUTH_LOGIN", target=actor.username, detail="Inicio de sesión exitoso")
        return {
            "token": token,
            "user": self.sanitize_user(user),
            "permissions": sorted(p.value for p in actor.permissions),
        }

    def resolve_actor_from_token(self, token: str) -> Optional[ActorContext]:
        payload = self.token_provider.verify_token(token)
        if not payload or "sub" not in payload:
            return None
        try:
            user_id = int(payload["sub"])
        except (TypeError, ValueError):
            return None
        user = self.repo.get_user_by_id(user_id)
        if not user or not user.is_active:
            return None
        return self._user_to_actor(user)

    def list_users(self, actor: ActorContext) -> List[Dict]:
        actor.require_permission(Permission.USERS_MANAGE)
        return [self.sanitize_user(u) for u in self.repo.get_users()]

    def create_user(self, actor: ActorContext, username: str, password: str, role: str = "PLAYER") -> Dict:
        actor.require_permission(Permission.USERS_MANAGE)
        clean_username = (username or "").strip()
        if not self.USERNAME_RE.fullmatch(clean_username):
            raise ValueError("El nombre de usuario debe tener 3–32 caracteres (letras, números, _, ., -).")
        if not password or len(password) < 6:
            raise ValueError("La contraseña debe tener al menos 6 caracteres.")
        if self.repo.get_user_by_username(clean_username):
            raise ValueError(f"El usuario '{clean_username}' ya existe.")

        try:
            parsed_role = Role(role.strip().upper())
        except ValueError:
            raise ValueError(f"Rol inválido '{role}'. Roles permitidos: ADMIN, PLAYER.")

        pw_hash = self.password_hasher.hash_password(password)
        created = self.repo.create_user(
            User(
                username=clean_username,
                password_hash=pw_hash,
                role=parsed_role,
                is_active=True,
            )
        )
        self.record_audit(
            actor,
            action="USER_CREATE",
            target=created.username,
            detail=f"Rol asignado: {created.role.value}",
        )
        return self.sanitize_user(created)

    def update_user_role(self, actor: ActorContext, user_id: int, new_role: str) -> Dict:
        actor.require_permission(Permission.USERS_MANAGE)
        target = self.repo.get_user_by_id(user_id)
        if not target:
            raise ValueError(f"Usuario con ID {user_id} no encontrado.")
        try:
            parsed_role = Role(new_role.strip().upper())
        except ValueError:
            raise ValueError(f"Rol inválido '{new_role}'. Roles permitidos: ADMIN, PLAYER.")

        # Impedir degradar al último ADMIN activo del sistema
        if target.role == Role.ADMIN and parsed_role != Role.ADMIN:
            active_admins = [u for u in self.repo.get_users() if u.role == Role.ADMIN and u.is_active]
            if len(active_admins) <= 1:
                raise ValueError("No puedes cambiar el rol del último administrador activo del sistema.")

        self.repo.update_user_role(user_id, parsed_role)
        updated = self.repo.get_user_by_id(user_id) or target
        self.record_audit(
            actor,
            action="USER_ROLE_CHANGE",
            target=updated.username,
            detail=f"{target.role.value} -> {parsed_role.value}",
        )
        return self.sanitize_user(updated)

    def toggle_user(self, actor: ActorContext, user_id: int, is_active: bool) -> Dict:
        actor.require_permission(Permission.USERS_MANAGE)
        target = self.repo.get_user_by_id(user_id)
        if not target:
            raise ValueError(f"Usuario con ID {user_id} no encontrado.")
        if not is_active and target.id == actor.user_id:
            raise ValueError("No puedes desactivar tu propia cuenta de usuario.")
        if not is_active and target.role == Role.ADMIN:
            active_admins = [u for u in self.repo.get_users() if u.role == Role.ADMIN and u.is_active]
            if len(active_admins) <= 1:
                raise ValueError("No puedes desactivar al último administrador activo.")

        self.repo.toggle_user(user_id, is_active)
        updated = self.repo.get_user_by_id(user_id) or target
        self.record_audit(
            actor,
            action="USER_TOGGLE",
            target=updated.username,
            detail="Activado" if is_active else "Desactivado",
        )
        return self.sanitize_user(updated)

    def change_own_password(self, actor: ActorContext, current_password: str, new_password: str) -> None:
        user = self.repo.get_user_by_id(actor.user_id)
        if not user:
            raise AuthenticationError("Usuario no encontrado.")
        if not self.password_hasher.verify_password(current_password or "", user.password_hash):
            raise AuthenticationError("La contraseña actual es incorrecta.")
        if not new_password or len(new_password) < 6:
            raise ValueError("La nueva contraseña debe tener al menos 6 caracteres.")
        new_hash = self.password_hasher.hash_password(new_password)
        self.repo.update_user_password(actor.user_id, new_hash)
        self.record_audit(actor, action="AUTH_PASSWORD_CHANGE", target=actor.username, detail="Contraseña actualizada")

    def list_audit_logs(self, actor: ActorContext, limit: int = 100) -> List[AuditEntry]:
        actor.require_permission(Permission.AUDIT_READ)
        return self.repo.get_audit_logs(limit=limit)
