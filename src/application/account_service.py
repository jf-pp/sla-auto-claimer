from typing import List, Optional
from src.domain.entities import PlayerAccount
from src.domain.ports import IStorageRepository


class AccountService:
    """Caso de Uso / Servicio de Aplicación para gestionar las cuentas de jugador.
    Hoy trabaja con 1 cuenta principal por defecto, pero toda la lógica y la interfaz
    están listas para agregar, activar/desactivar o eliminar N cuentas en el futuro.
    """

    DEFAULT_INITIAL_PID = "4406E06539DD4EB1B8764B08A675A43F"

    def __init__(self, repo: IStorageRepository, default_pid: Optional[str] = None) -> None:
        self.repo = repo
        self.default_pid = (default_pid or self.DEFAULT_INITIAL_PID).strip().upper()
        self._ensure_initial_account()

    def _ensure_initial_account(self) -> None:
        """Si la base de datos está vacía, registra automáticamente la cuenta principal inicial."""
        accounts = self.repo.get_accounts(only_active=False)
        if not accounts and self.default_pid:
            initial = PlayerAccount(
                pid=self.default_pid,
                alias="Cuenta Principal",
                lang_cd="ES_ES",
                game_code="sololv",
                is_active=True,
            )
            self.repo.save_account(initial)

    def list_accounts(self, only_active: bool = False) -> List[PlayerAccount]:
        return self.repo.get_accounts(only_active=only_active)

    def upsert_account(self, pid: str, alias: str = "Cuenta SLA", lang_cd: str = "ES_ES", is_active: bool = True) -> PlayerAccount:
        clean_pid = pid.strip().upper()
        if not clean_pid or len(clean_pid) < 10:
            raise ValueError("El Member ID (PID) debe tener al menos 10 caracteres alfanuméricos.")
        account = PlayerAccount(
            pid=clean_pid,
            alias=alias.strip() or f"Cuenta {clean_pid[:6]}",
            lang_cd=lang_cd.strip() or "ES_ES",
            game_code="sololv",
            is_active=is_active,
        )
        return self.repo.save_account(account)

    def set_account_active(self, pid: str, is_active: bool) -> bool:
        return self.repo.toggle_account(pid, is_active)

    def remove_account(self, pid: str) -> bool:
        return self.repo.delete_account(pid)
