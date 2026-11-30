import json
import os
import sqlite3
from typing import List, Optional
from src.domain.entities import ClaimRecord, ClaimStatus, PlayerAccount, VideoMetadata
from src.domain.ports import IStorageRepository


class SQLiteRepository(IStorageRepository):
    """Implementación en SQLite del repositorio de persistencia.
    Soporta múltiples cuentas (1 activa ahora, N en el futuro), caché de videos de YouTube
    y deduplicación estricta por (account_pid, coupon_code) + descarte global de códigos expirados.
    """

    def __init__(self, db_path: str = "data/sla_claimer.db") -> None:
        self.db_path = db_path
        os.makedirs(os.path.dirname(os.path.abspath(self.db_path)), exist_ok=True)
        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._get_conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS accounts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    pid TEXT UNIQUE NOT NULL,
                    alias TEXT NOT NULL,
                    lang_cd TEXT NOT NULL DEFAULT 'ES_ES',
                    game_code TEXT NOT NULL DEFAULT 'sololv',
                    is_active INTEGER NOT NULL DEFAULT 1,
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

    # --- Gestión de Cuentas ---
    def get_accounts(self, only_active: bool = False) -> List[PlayerAccount]:
        query = "SELECT * FROM accounts"
        if only_active:
            query += " WHERE is_active = 1"
        query += " ORDER BY id ASC"
        with self._get_conn() as conn:
            rows = conn.execute(query).fetchall()
            return [
                PlayerAccount(
                    id=row["id"],
                    pid=row["pid"],
                    alias=row["alias"],
                    lang_cd=row["lang_cd"],
                    game_code=row["game_code"],
                    is_active=bool(row["is_active"]),
                    created_at=row["created_at"],
                )
                for row in rows
            ]

    def get_account_by_pid(self, pid: str) -> Optional[PlayerAccount]:
        with self._get_conn() as conn:
            row = conn.execute("SELECT * FROM accounts WHERE pid = ?", (pid.strip().upper(),)).fetchone()
            if not row:
                return None
            return PlayerAccount(
                id=row["id"],
                pid=row["pid"],
                alias=row["alias"],
                lang_cd=row["lang_cd"],
                game_code=row["game_code"],
                is_active=bool(row["is_active"]),
                created_at=row["created_at"],
            )

    def save_account(self, account: PlayerAccount) -> PlayerAccount:
        clean_pid = account.pid.strip().upper()
        with self._get_conn() as conn:
            conn.execute(
                """
                INSERT INTO accounts (pid, alias, lang_cd, game_code, is_active, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(pid) DO UPDATE SET
                    alias = excluded.alias,
                    lang_cd = excluded.lang_cd,
                    game_code = excluded.game_code,
                    is_active = excluded.is_active
                """,
                (
                    clean_pid,
                    account.alias.strip(),
                    account.lang_cd.strip(),
                    account.game_code.strip(),
                    1 if account.is_active else 0,
                    account.created_at,
                ),
            )
        return self.get_account_by_pid(clean_pid) or account

    def toggle_account(self, pid: str, is_active: bool) -> bool:
        with self._get_conn() as conn:
            cur = conn.execute(
                "UPDATE accounts SET is_active = ? WHERE pid = ?",
                (1 if is_active else 0, pid.strip().upper()),
            )
            return cur.rowcount > 0

    def delete_account(self, pid: str) -> bool:
        with self._get_conn() as conn:
            cur = conn.execute("DELETE FROM accounts WHERE pid = ?", (pid.strip().upper(),))
            return cur.rowcount > 0

    # --- Gestión de Videos Procesados (Caché Anti-Ban YouTube) ---
    def is_video_processed(self, video_id: str) -> bool:
        with self._get_conn() as conn:
            row = conn.execute(
                "SELECT 1 FROM processed_videos WHERE video_id = ?", (video_id,)
            ).fetchone()
            return row is not None

    def save_processed_video(self, video: VideoMetadata) -> None:
        from datetime import datetime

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
            return VideoMetadata(
                video_id=row["video_id"],
                title=row["title"],
                published_at=row["published_at"],
                description=row["description"],
                video_url=row["video_url"],
                channel_name=row["channel_name"],
                extracted_codes=json.loads(row["extracted_codes_json"]),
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
            # Si fue un error temporal de red o rate limit, permitimos reintentar luego;
            # si fue SUCCESS, ALREADY_USED, EXPIRED o INVALID, NUNCA se vuelve a enviar.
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

    def get_claim_history(self, account_pid: Optional[str] = None, limit: int = 100) -> List[ClaimRecord]:
        query = "SELECT * FROM claim_history"
        params: list = []
        if account_pid:
            query += " WHERE account_pid = ?"
            params.append(account_pid.strip().upper())
        query += " ORDER BY id DESC LIMIT ?"
        params.append(limit)

        with self._get_conn() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
            return [
                ClaimRecord(
                    id=row["id"],
                    account_pid=row["account_pid"],
                    coupon_code=row["coupon_code"],
                    status=ClaimStatus(row["status"]),
                    reward_name=row["reward_name"],
                    message=row["message"],
                    source_video_id=row["source_video_id"],
                    claimed_at=row["claimed_at"],
                )
                for row in rows
            ]
