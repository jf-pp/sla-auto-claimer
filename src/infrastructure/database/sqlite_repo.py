from contextlib import contextmanager
from datetime import datetime
import json
import logging
import os
import sqlite3
from typing import Iterator, List, Optional
from src.domain.code_extractor import CodeExtractor
from src.domain.entities import (
    AccountSummary,
    AuditEntry,
    ClaimRecord,
    ClaimStatus,
    CodeSuggestion,
    PlayerAccount,
    User,
    VideoMetadata,
)
from src.domain.ports import IStorageRepository
from src.domain.rbac import Role
from src.domain.translations import ResponseTranslator

logger = logging.getLogger(__name__)


class SQLiteRepository(IStorageRepository):
    """Implementación en SQLite del repositorio de persistencia.
    Soporta múltiples cuentas (1 activa ahora, N en el futuro), estadísticas agregadas por cuenta,
    caché de videos de YouTube y deduplicación estricta por (account_pid, coupon_code)
    + descarte global de códigos expirados.
    """

    def __init__(self, db_path: str = "data/sla_claimer.db") -> None:
        self.db_path = db_path
        os.makedirs(os.path.dirname(os.path.abspath(self.db_path)), exist_ok=True)
        self._init_db()

    @contextmanager
    def _get_conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._get_conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'PLAYER',
                    is_active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS audit_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    actor_user_id INTEGER NOT NULL,
                    actor_username TEXT NOT NULL,
                    actor_role TEXT NOT NULL,
                    action TEXT NOT NULL,
                    target TEXT NOT NULL DEFAULT '',
                    detail TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS accounts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    pid TEXT UNIQUE NOT NULL,
                    alias TEXT NOT NULL,
                    lang_cd TEXT NOT NULL DEFAULT 'ES_ES',
                    game_code TEXT NOT NULL DEFAULT 'sololv',
                    is_active INTEGER NOT NULL DEFAULT 1,
                    notes TEXT NOT NULL DEFAULT '',
                    owner_user_id INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS processed_videos (
                    video_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    published_at TEXT NOT NULL,
                    description TEXT NOT NULL,
                    video_url TEXT NOT NULL,
                    channel_name TEXT NOT NULL,
                    extracted_codes_json TEXT NOT NULL,
                    processed_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS claim_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    account_pid TEXT NOT NULL,
                    coupon_code TEXT NOT NULL,
                    status TEXT NOT NULL,
                    reward_name TEXT NOT NULL DEFAULT '',
                    message TEXT NOT NULL DEFAULT '',
                    source_video_id TEXT NOT NULL DEFAULT 'MANUAL',
                    claimed_at TEXT NOT NULL,
                    UNIQUE(account_pid, coupon_code)
                );

                CREATE INDEX IF NOT EXISTS idx_claim_pid_code ON claim_history(account_pid, coupon_code);
                CREATE INDEX IF NOT EXISTS idx_claim_code_status ON claim_history(coupon_code, status);
                """
            )
            # Migraciones automáticas no destructivas en 'accounts'
            cols = [row["name"] for row in conn.execute("PRAGMA table_info(accounts)").fetchall()]
            if "notes" not in cols:
                conn.execute("ALTER TABLE accounts ADD COLUMN notes TEXT NOT NULL DEFAULT ''")
            if "owner_user_id" not in cols:
                conn.execute("ALTER TABLE accounts ADD COLUMN owner_user_id INTEGER NOT NULL DEFAULT 1")

            # Migraciones puntuales versionadas con PRAGMA user_version (se ejecutan una sola vez)
            version_row = conn.execute("PRAGMA user_version").fetchone()
            current_version = int(version_row[0]) if version_row else 0
            if current_version < 1:
                # Re-clasificar registros antiguos donde Netmarble devolvió "잘못된 쿠폰 번호입니다" (código inválido)
                # pero se habían guardado como ALREADY_USED por tener errorCode 24004
                conn.execute(
                    """
                    UPDATE claim_history
                    SET status = ?
                    WHERE status = ? AND message LIKE '%잘못된 쿠폰 번호입니다%'
                    """,
                    (ClaimStatus.INVALID.value, ClaimStatus.ALREADY_USED.value),
                )

                # Limpiar del historial las palabras del primer extractor que no eran códigos reales
                # (incluyendo 'THANNIV' que había perdido el prefijo '25' de '25THANNIV')
                false_tokens = (
                    "THANNIV", "RULETA", "DIARIA", "SEMANAL", "COMPLETA",
                    "NOVIEMBRE", "KAMISH", "THALIA", "GREMIO", "OSCURIDAD",
                )
                placeholders = ",".join("?" for _ in false_tokens)
                conn.execute(
                    f"DELETE FROM claim_history WHERE coupon_code IN ({placeholders})",
                    false_tokens,
                )

                # Re-extraer con el CodeExtractor corregido los códigos de los videos en caché
                videos = conn.execute("SELECT video_id, description FROM processed_videos").fetchall()
                for v in videos:
                    fresh_codes = CodeExtractor.extract_codes(v["description"] or "")
                    conn.execute(
                        "UPDATE processed_videos SET extracted_codes_json = ? WHERE video_id = ?",
                        (json.dumps(fresh_codes), v["video_id"]),
                    )
                conn.execute("PRAGMA user_version = 1")
                logger.info("Migración inicial de limpieza SQLite aplicada (user_version=1).")

    @staticmethod
    def _row_to_user(row: sqlite3.Row) -> User:
        return User(
            id=row["id"],
            username=row["username"],
            password_hash=row["password_hash"],
            role=Role(row["role"]),
            is_active=bool(row["is_active"]),
            created_at=row["created_at"],
        )

    @staticmethod
    def _row_to_account(row: sqlite3.Row) -> PlayerAccount:
        keys = row.keys()
        return PlayerAccount(
            id=row["id"],
            pid=row["pid"],
            alias=row["alias"],
            lang_cd=row["lang_cd"],
            game_code=row["game_code"],
            is_active=bool(row["is_active"]),
            notes=row["notes"] if "notes" in keys and row["notes"] else "",
            owner_user_id=int(row["owner_user_id"]) if "owner_user_id" in keys and row["owner_user_id"] is not None else 1,
            created_at=row["created_at"],
        )

    # --- Gestión de Usuarios y Roles (RBAC) ---
    def get_users(self) -> List[User]:
        with self._get_conn() as conn:
            rows = conn.execute("SELECT * FROM users ORDER BY id ASC").fetchall()
            return [self._row_to_user(row) for row in rows]

    def get_user_by_id(self, user_id: int) -> Optional[User]:
        with self._get_conn() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (int(user_id),)).fetchone()
            return self._row_to_user(row) if row else None

    def get_user_by_username(self, username: str) -> Optional[User]:
        with self._get_conn() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE LOWER(username) = LOWER(?)",
                (username.strip(),),
            ).fetchone()
            return self._row_to_user(row) if row else None

    def create_user(self, user: User) -> User:
        clean_username = user.username.strip()
        with self._get_conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO users (username, password_hash, role, is_active, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    clean_username,
                    user.password_hash,
                    user.role.value if isinstance(user.role, Role) else str(user.role),
                    1 if user.is_active else 0,
                    user.created_at,
                ),
            )
            user.id = cur.lastrowid
        return self.get_user_by_username(clean_username) or user

    def update_user_role(self, user_id: int, role: Role) -> bool:
        with self._get_conn() as conn:
            cur = conn.execute(
                "UPDATE users SET role = ? WHERE id = ?",
                (role.value if isinstance(role, Role) else str(role), int(user_id)),
            )
            return cur.rowcount > 0

    def toggle_user(self, user_id: int, is_active: bool) -> bool:
        with self._get_conn() as conn:
            cur = conn.execute(
                "UPDATE users SET is_active = ? WHERE id = ?",
                (1 if is_active else 0, int(user_id)),
            )
            return cur.rowcount > 0

    def update_user_password(self, user_id: int, password_hash: str) -> bool:
        with self._get_conn() as conn:
            cur = conn.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (password_hash, int(user_id)),
            )
            return cur.rowcount > 0

    # --- Auditoría ---
    def save_audit_entry(self, entry: AuditEntry) -> AuditEntry:
        with self._get_conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO audit_logs (actor_user_id, actor_username, actor_role, action, target, detail, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(entry.actor_user_id),
                    entry.actor_username,
                    entry.actor_role,
                    entry.action,
                    entry.target,
                    entry.detail,
                    entry.created_at,
                ),
            )
            entry.id = cur.lastrowid
            return entry

    def get_audit_logs(self, limit: int = 100) -> List[AuditEntry]:
        with self._get_conn() as conn:
            rows = conn.execute(
                "SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?",
                (max(1, min(int(limit), 500)),),
            ).fetchall()
            return [
                AuditEntry(
                    id=row["id"],
                    actor_user_id=int(row["actor_user_id"]),
                    actor_username=row["actor_username"],
                    actor_role=row["actor_role"],
                    action=row["action"],
                    target=row["target"],
                    detail=row["detail"],
                    created_at=row["created_at"],
                )
                for row in rows
            ]

    # --- Gestión de Cuentas ---
    def get_accounts(self, only_active: bool = False, owner_user_id: Optional[int] = None) -> List[PlayerAccount]:
        query = "SELECT * FROM accounts"
        conditions: List[str] = []
        params: list = []
        if only_active:
            conditions.append("is_active = 1")
        if owner_user_id is not None:
            conditions.append("owner_user_id = ?")
            params.append(int(owner_user_id))
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        query += " ORDER BY id ASC"
        with self._get_conn() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
            return [self._row_to_account(row) for row in rows]

    def get_account_by_id(self, account_id: int) -> Optional[PlayerAccount]:
        with self._get_conn() as conn:
            row = conn.execute("SELECT * FROM accounts WHERE id = ?", (int(account_id),)).fetchone()
            return self._row_to_account(row) if row else None

    def get_account_by_pid(self, pid: str) -> Optional[PlayerAccount]:
        with self._get_conn() as conn:
            row = conn.execute("SELECT * FROM accounts WHERE pid = ?", (pid.strip().upper(),)).fetchone()
            return self._row_to_account(row) if row else None

    def get_account_summaries(self, owner_user_id: Optional[int] = None) -> List[AccountSummary]:
        """Devuelve las cuentas (filtradas opcionalmente por propietario) con estadísticas agregadas."""
        where_clause = " WHERE a.owner_user_id = ?" if owner_user_id is not None else ""
        params = (int(owner_user_id),) if owner_user_id is not None else ()
        query = f"""
            SELECT
                a.*,
                COALESCE(SUM(CASE WHEN h.status = 'SUCCESS' THEN 1 ELSE 0 END), 0) AS success_count,
                COALESCE(SUM(CASE WHEN h.status = 'ALREADY_USED' THEN 1 ELSE 0 END), 0) AS already_used_count,
                COALESCE(SUM(CASE WHEN h.status IN ('ERROR', 'RATE_LIMITED', 'INVALID_PID') THEN 1 ELSE 0 END), 0) AS error_count,
                COUNT(h.id) AS total_attempts,
                MAX(CASE WHEN h.status = 'SUCCESS' THEN h.claimed_at ELSE NULL END) AS last_claimed_at,
                COALESCE(MAX(CASE WHEN h.status = 'INVALID_PID' THEN 1 ELSE 0 END), 0) AS has_invalid_pid_alert
            FROM accounts a
            LEFT JOIN claim_history h ON a.pid = h.account_pid
            {where_clause}
            GROUP BY a.id
            ORDER BY a.id ASC
        """
        with self._get_conn() as conn:
            rows = conn.execute(query, params).fetchall()
            summaries: List[AccountSummary] = []
            for row in rows:
                acc = self._row_to_account(row)
                pending_row = conn.execute(
                    """
                    SELECT COUNT(DISTINCT coupon_code) AS cnt
                    FROM claim_history
                    WHERE status IN (?, ?)
                      AND coupon_code NOT IN (
                          SELECT DISTINCT coupon_code FROM claim_history
                          WHERE status IN (?, ?)
                      )
                      AND coupon_code NOT IN (
                          SELECT DISTINCT coupon_code FROM claim_history
                          WHERE account_pid = ? AND status IN (?, ?, ?, ?)
                      )
                    """,
                    (
                        ClaimStatus.SUCCESS.value,
                        ClaimStatus.ALREADY_USED.value,
                        ClaimStatus.EXPIRED.value,
                        ClaimStatus.INVALID.value,
                        acc.pid,
                        ClaimStatus.SUCCESS.value,
                        ClaimStatus.ALREADY_USED.value,
                        ClaimStatus.EXPIRED.value,
                        ClaimStatus.INVALID.value,
                    ),
                ).fetchone()
                summaries.append(
                    AccountSummary(
                        account=acc,
                        success_count=int(row["success_count"] or 0),
                        already_used_count=int(row["already_used_count"] or 0),
                        error_count=int(row["error_count"] or 0),
                        total_attempts=int(row["total_attempts"] or 0),
                        last_claimed_at=row["last_claimed_at"],
                        has_invalid_pid_alert=bool(row["has_invalid_pid_alert"]),
                        pending_known_codes_count=int(pending_row["cnt"] or 0) if pending_row else 0,
                    )
                )
            return summaries

    def save_account(self, account: PlayerAccount) -> PlayerAccount:
        clean_pid = account.pid.strip().upper()
        owner_id = int(account.owner_user_id) if account.owner_user_id is not None else 1
        with self._get_conn() as conn:
            conn.execute(
                """
                INSERT INTO accounts (pid, alias, lang_cd, game_code, is_active, notes, owner_user_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(pid) DO UPDATE SET
                    alias = excluded.alias,
                    lang_cd = excluded.lang_cd,
                    game_code = excluded.game_code,
                    is_active = excluded.is_active,
                    notes = excluded.notes
                """,
                (
                    clean_pid,
                    account.alias.strip(),
                    account.lang_cd.strip(),
                    account.game_code.strip(),
                    1 if account.is_active else 0,
                    (account.notes or "").strip(),
                    owner_id,
                    account.created_at,
                ),
            )
        return self.get_account_by_pid(clean_pid) or account

    def update_account_by_id(self, account_id: int, account: PlayerAccount) -> Optional[PlayerAccount]:
        """Actualiza los datos de una cuenta existente por su ID (incluyendo si cambió su PID,
        migrando en cascada el historial de esa cuenta).
        """
        existing = self.get_account_by_id(account_id)
        if not existing:
            return None

        new_pid = account.pid.strip().upper()
        old_pid = existing.pid.strip().upper()

        with self._get_conn() as conn:
            conn.execute(
                """
                UPDATE accounts
                SET pid = ?, alias = ?, lang_cd = ?, game_code = ?, is_active = ?, notes = ?
                WHERE id = ?
                """,
                (
                    new_pid,
                    account.alias.strip(),
                    account.lang_cd.strip(),
                    account.game_code.strip(),
                    1 if account.is_active else 0,
                    (account.notes or "").strip(),
                    int(account_id),
                ),
            )
            if new_pid != old_pid:
                conn.execute(
                    "UPDATE claim_history SET account_pid = ? WHERE account_pid = ?",
                    (new_pid, old_pid),
                )
        return self.get_account_by_id(account_id)

    def toggle_account(self, pid: str, is_active: bool) -> bool:
        with self._get_conn() as conn:
            cur = conn.execute(
                "UPDATE accounts SET is_active = ? WHERE pid = ?",
                (1 if is_active else 0, pid.strip().upper()),
            )
            return cur.rowcount > 0

    def delete_account(self, pid: str, delete_history: bool = False) -> bool:
        clean_pid = pid.strip().upper()
        with self._get_conn() as conn:
            if delete_history:
                conn.execute("DELETE FROM claim_history WHERE account_pid = ?", (clean_pid,))
            cur = conn.execute("DELETE FROM accounts WHERE pid = ?", (clean_pid,))
            return cur.rowcount > 0

    def clear_account_errors(self, pid: str) -> int:
        clean_pid = pid.strip().upper()
        with self._get_conn() as conn:
            cur = conn.execute(
                """
                DELETE FROM claim_history
                WHERE account_pid = ? AND status IN (?, ?, ?)
                """,
                (
                    clean_pid,
                    ClaimStatus.ERROR.value,
                    ClaimStatus.RATE_LIMITED.value,
                    ClaimStatus.INVALID_PID.value,
                ),
            )
            return cur.rowcount

    # --- Gestión de Videos Procesados (Caché Anti-Ban YouTube) ---
    def is_video_processed(self, video_id: str) -> bool:
        with self._get_conn() as conn:
            row = conn.execute(
                "SELECT 1 FROM processed_videos WHERE video_id = ?", (video_id,)
            ).fetchone()
            return row is not None

    def save_processed_video(self, video: VideoMetadata) -> None:
        with self._get_conn() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO processed_videos
                (video_id, title, published_at, description, video_url, channel_name, extracted_codes_json, processed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    video.video_id,
                    video.title,
                    video.published_at,
                    video.description,
                    video.video_url,
                    video.channel_name,
                    json.dumps(video.extracted_codes),
                    datetime.now().isoformat(),
                ),
            )

    def get_last_processed_video(self) -> Optional[VideoMetadata]:
        with self._get_conn() as conn:
            row = conn.execute(
                "SELECT * FROM processed_videos ORDER BY processed_at DESC LIMIT 1"
            ).fetchone()
            if not row:
                return None
            description = row["description"] or ""
            fresh_codes, review_candidates = (
                CodeExtractor.analyze_description(description)
                if description
                else (json.loads(row["extracted_codes_json"]), [])
            )
            return VideoMetadata(
                video_id=row["video_id"],
                title=row["title"],
                published_at=row["published_at"],
                description=description,
                video_url=row["video_url"],
                channel_name=row["channel_name"],
                extracted_codes=fresh_codes,
                review_candidates=review_candidates,
            )

    # --- Gestión de Historial y Deduplicación Anti-Ban Netmarble ---
    def has_account_tried_code(self, account_pid: str, coupon_code: str) -> bool:
        """Devuelve True si esta cuenta ya procesó este código con un estado definitivo."""
        with self._get_conn() as conn:
            row = conn.execute(
                """
                SELECT status FROM claim_history
                WHERE account_pid = ? AND coupon_code = ?
                """,
                (account_pid.strip().upper(), coupon_code.strip().upper()),
            ).fetchone()
            if not row:
                return False
            return row["status"] in (
                ClaimStatus.SUCCESS.value,
                ClaimStatus.ALREADY_USED.value,
                ClaimStatus.EXPIRED.value,
                ClaimStatus.INVALID.value,
            )

    def is_code_globally_dead(self, coupon_code: str) -> bool:
        """Devuelve True si el código ya dio EXPIRED o INVALID en cualquier cuenta,
        para no enviarlo en las demás cuentas y proteger la IP de alertas por fuerza bruta.
        """
        with self._get_conn() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM claim_history
                WHERE coupon_code = ? AND status IN (?, ?)
                LIMIT 1
                """,
                (
                    coupon_code.strip().upper(),
                    ClaimStatus.EXPIRED.value,
                    ClaimStatus.INVALID.value,
                ),
            ).fetchone()
            return row is not None

    def save_claim_record(self, record: ClaimRecord) -> ClaimRecord:
        with self._get_conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO claim_history
                (account_pid, coupon_code, status, reward_name, message, source_video_id, claimed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(account_pid, coupon_code) DO UPDATE SET
                    status = excluded.status,
                    reward_name = CASE WHEN excluded.reward_name != '' THEN excluded.reward_name ELSE claim_history.reward_name END,
                    message = excluded.message,
                    claimed_at = excluded.claimed_at
                """,
                (
                    record.account_pid.strip().upper(),
                    record.coupon_code.strip().upper(),
                    record.status.value if isinstance(record.status, ClaimStatus) else str(record.status),
                    record.reward_name,
                    record.message,
                    record.source_video_id,
                    record.claimed_at,
                ),
            )
            record.id = cur.lastrowid
            return record

    def get_claim_history(
        self,
        account_pid: Optional[str] = None,
        limit: int = 100,
        owner_user_id: Optional[int] = None,
    ) -> List[ClaimRecord]:
        return self.search_claim_history(
            query=None,
            account_pid=account_pid,
            status=None,
            limit=limit,
            owner_user_id=owner_user_id,
        )

    def search_claim_history(
        self,
        query: Optional[str] = None,
        account_pid: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 100,
        owner_user_id: Optional[int] = None,
    ) -> List[ClaimRecord]:
        sql = "SELECT * FROM claim_history"
        conditions: List[str] = []
        params: list = []

        if owner_user_id is not None:
            conditions.append("account_pid IN (SELECT pid FROM accounts WHERE owner_user_id = ?)")
            params.append(int(owner_user_id))

        if account_pid and account_pid.strip():
            conditions.append("account_pid = ?")
            params.append(account_pid.strip().upper())

        if status and status.strip():
            conditions.append("status = ?")
            params.append(status.strip().upper())

        clean_q = (query or "").strip()
        if clean_q:
            like_val = f"%{clean_q.upper()}%"
            conditions.append(
                "(UPPER(coupon_code) LIKE ? OR UPPER(reward_name) LIKE ? OR UPPER(message) LIKE ? OR UPPER(source_video_id) LIKE ?)"
            )
            params.extend([like_val, like_val, like_val, like_val])

        if conditions:
            sql += " WHERE " + " AND ".join(conditions)

        sql += " ORDER BY id DESC LIMIT ?"
        params.append(max(1, min(int(limit), 500)))

        with self._get_conn() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
            return [
                ClaimRecord(
                    id=row["id"],
                    account_pid=row["account_pid"],
                    coupon_code=row["coupon_code"],
                    status=ClaimStatus(row["status"]),
                    reward_name=ResponseTranslator.translate_reward(row["reward_name"]),
                    message=ResponseTranslator.translate_message(row["message"]),
                    source_video_id=row["source_video_id"],
                    claimed_at=row["claimed_at"],
                )
                for row in rows
            ]

    def suggest_codes(
        self,
        query: str = "",
        account_pid: Optional[str] = None,
        limit: int = 10,
        owner_user_id: Optional[int] = None,
    ) -> List[CodeSuggestion]:
        clean_q = (query or "").strip().upper()
        safe_limit = max(1, min(int(limit), 30))

        sql = """
            SELECT coupon_code, status, account_pid, reward_name, claimed_at
            FROM claim_history
        """
        conditions: List[str] = []
        params: list = []

        if owner_user_id is not None:
            conditions.append("account_pid IN (SELECT pid FROM accounts WHERE owner_user_id = ?)")
            params.append(int(owner_user_id))

        if account_pid and account_pid.strip():
            conditions.append("account_pid = ?")
            params.append(account_pid.strip().upper())

        if clean_q:
            conditions.append("UPPER(coupon_code) LIKE ?")
            params.append(f"%{clean_q}%")

        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        sql += " ORDER BY claimed_at DESC, id DESC"

        status_priority = {
            ClaimStatus.SUCCESS.value: 0,
            ClaimStatus.ALREADY_USED.value: 1,
            ClaimStatus.EXPIRED.value: 2,
            ClaimStatus.INVALID.value: 3,
            ClaimStatus.INVALID_PID.value: 4,
            ClaimStatus.RATE_LIMITED.value: 5,
            ClaimStatus.ERROR.value: 6,
            ClaimStatus.SKIPPED_LOCAL.value: 7,
        }

        grouped: dict = {}
        with self._get_conn() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
            for row in rows:
                code = row["coupon_code"]
                st = row["status"]
                pid = row["account_pid"]
                reward = ResponseTranslator.translate_reward(row["reward_name"] or "")
                claimed_at = row["claimed_at"]

                if code not in grouped:
                    grouped[code] = {
                        "coupon_code": code,
                        "statuses": [],
                        "account_pids": [],
                        "reward_name": reward,
                        "last_claimed_at": claimed_at,
                    }
                entry = grouped[code]
                if st not in entry["statuses"]:
                    entry["statuses"].append(st)
                if pid not in entry["account_pids"]:
                    entry["account_pids"].append(pid)
                if not entry["reward_name"] and reward:
                    entry["reward_name"] = reward
                if claimed_at and (not entry["last_claimed_at"] or claimed_at > entry["last_claimed_at"]):
                    entry["last_claimed_at"] = claimed_at

        suggestions: List[CodeSuggestion] = []
        for entry in grouped.values():
            best_status_str = min(
                entry["statuses"],
                key=lambda s: status_priority.get(s, 99),
            )
            suggestions.append(
                CodeSuggestion(
                    coupon_code=entry["coupon_code"],
                    primary_status=ClaimStatus(best_status_str),
                    statuses=entry["statuses"],
                    account_pids=entry["account_pids"],
                    reward_name=entry["reward_name"],
                    last_claimed_at=entry["last_claimed_at"],
                )
            )

        # Priorizar coincidencia exacta -> prefijo -> alfabético (o más reciente si la búsqueda está vacía)
        if not clean_q:
            suggestions.sort(key=lambda s: s.last_claimed_at or "", reverse=True)
        else:
            suggestions.sort(
                key=lambda s: (
                    0 if s.coupon_code == clean_q else (1 if s.coupon_code.startswith(clean_q) else 2),
                    s.coupon_code,
                )
            )

        return suggestions[:safe_limit]

    def get_pending_known_codes_for_account(self, account_pid: str) -> List[str]:
        """Devuelve códigos activos conocidos (SUCCESS o ALREADY_USED en otras cuentas,
        no expirados ni inválidos) que esta cuenta específica todavía no ha intentado.
        """
        clean_pid = account_pid.strip().upper()
        sql = """
            SELECT coupon_code
            FROM claim_history
            WHERE status IN (?, ?)
              AND coupon_code NOT IN (
                  SELECT DISTINCT coupon_code FROM claim_history
                  WHERE status IN (?, ?)
              )
              AND coupon_code NOT IN (
                  SELECT DISTINCT coupon_code FROM claim_history
                  WHERE account_pid = ? AND status IN (?, ?, ?, ?)
              )
            GROUP BY coupon_code
            ORDER BY MAX(claimed_at) DESC, MAX(id) DESC
        """
        with self._get_conn() as conn:
            rows = conn.execute(
                sql,
                (
                    ClaimStatus.SUCCESS.value,
                    ClaimStatus.ALREADY_USED.value,
                    ClaimStatus.EXPIRED.value,
                    ClaimStatus.INVALID.value,
                    clean_pid,
                    ClaimStatus.SUCCESS.value,
                    ClaimStatus.ALREADY_USED.value,
                    ClaimStatus.EXPIRED.value,
                    ClaimStatus.INVALID.value,
                ),
            ).fetchall()
            return [row["coupon_code"] for row in rows]
