import os
import tempfile
import unittest
from typing import Callable, List, Optional
from src.application.account_service import AccountService
from src.application.claim_service import AutoClaimService
from src.domain.code_extractor import CodeExtractor
from src.domain.entities import ClaimStatus, PlayerAccount, RedeemResult, VideoMetadata
from src.domain.ports import ICouponRedeemer, IVideoProvider
from src.infrastructure.database.sqlite_repo import SQLiteRepository
from src.infrastructure.youtube.youtube_provider import YouTubeProvider

SYNTHETIC_PID_PRIMARY = "00001111222233334444555566667777"


class FakeVideoProvider(IVideoProvider):
    def __init__(self, video: VideoMetadata, recent_videos: Optional[List[VideoMetadata]] = None) -> None:
        self.video = video
        self.recent_videos = recent_videos if recent_videos is not None else [video]

    def get_latest_video(self) -> Optional[VideoMetadata]:
        return self.video

    def get_recent_videos(self, limit: int = 15) -> List[VideoMetadata]:
        return self.recent_videos[:limit]

    def get_video_by_id_or_url(self, video_ref: str) -> Optional[VideoMetadata]:
        extracted = YouTubeProvider.extract_video_id(video_ref) or video_ref.strip()
        for v in self.recent_videos:
            if v.video_id == extracted or v.video_url == video_ref.strip():
                return v
        return None


class FakeCouponRedeemer(ICouponRedeemer):
    def __init__(self, status_by_code: dict) -> None:
        self.status_by_code = status_by_code
        self.calls = []
        self.session_resets = 0

    def reset_session(self) -> None:
        self.session_resets += 1

    def redeem_code(
        self,
        account: PlayerAccount,
        coupon_code: str,
        on_progress: Optional[Callable[[str], None]] = None,
    ) -> RedeemResult:
        self.calls.append((account.pid, coupon_code))
        status = self.status_by_code.get(coupon_code, ClaimStatus.SUCCESS)
        return RedeemResult(
            coupon_code=coupon_code,
            account_pid=account.pid,
            status=status,
            reward_name="1000 Piedras de Esencia" if status == ClaimStatus.SUCCESS else "",
            message=f"Simulación {status.value}",
            should_trip_circuit_breaker=(status == ClaimStatus.RATE_LIMITED),
            is_globally_dead_code=(status in (ClaimStatus.EXPIRED, ClaimStatus.INVALID)),
        )


class TestLayeredArchitectureAndAntiBan(unittest.TestCase):
    def test_code_extractor_nomidor_description(self):
        sample_desc = """
        ¡Nuevo video de Solo Leveling Arise con las mejores guías!
        Canjea tus códigos aquí: https://coupon.netmarble.com/sololv

        CÓDIGOS ACTIVOS DEL JUEGO:
        - HUNT3RGU1DE (10 Tickets)
        - SLARISE2026 - 1000 Piedras de esencia
        • NOMIDOR777 : Oro gratis

        Sígueme en redes sociales:
        https://discord.gg/ABCDEFG123
        https://youtube.com/watch?v=XYZ987654
        #SOLOLEVELING #ARISE #NETMARBLE
        """
        codes = CodeExtractor.extract_codes(sample_desc)
        self.assertEqual(codes, ["HUNT3RGU1DE", "SLARISE2026", "NOMIDOR777"])
        # Verificar que stopwords como SOLOLEVELING, YOUTUBE, DISCORD fueron bloqueadas
        self.assertNotIn("SOLOLEVELING", codes)
        self.assertNotIn("NETMARBLE", codes)

    def test_code_extractor_real_nomidor_25thanniv_description(self):
        real_nomidor_desc = """
        Solo Leveling Arise. El nuevo Jefe de Gremio es diferente a lo que hemos visto hasta ahora!
        VOLVIO EL PARTNER PLUS CON CODIGOS GRATIS!: https://creator.netmarble.com/en/sololv/ranking/nomidor

        NUEVA RULETA DIARIA/SEMANAL: https://slvshop.netmarble.com/en/item

        (Valido hasta el 16 Diciembre)
        NOVUDCOUP
        DALUGOPLAYNOW
        THALIACODEROSSI
        BEYONDUPD4TE
        25THANNIV
        WITHYOUHUNTERS
        ENDLESSAR1SE
        BEYONDAR1SE
        HUNT3RGU1DE

        Quieres más contenido interesante? Mira estos videos!
        GUIA COMPLETA UPDATE NOVIEMBRE: https://www.youtube.com/watch?v=HR7a4z8
        GUIA ARMAS DE KAMISH: https://www.youtube.com/watch?v=M2cKvAk1UFM
        GUIA THALIA DE ROSSI: https://www.youtube.com/watch?v=Pp1KGERDXp8
        GUIA JEFE GREMIO FUEGO OSCURIDAD: https://www.youtube.com/watch?v=MtzHDxrdve8
        """
        codes = CodeExtractor.extract_codes(real_nomidor_desc)
        self.assertEqual(
            codes,
            [
                "NOVUDCOUP",
                "DALUGOPLAYNOW",
                "THALIACODEROSSI",
                "BEYONDUPD4TE",
                "25THANNIV",
                "WITHYOUHUNTERS",
                "ENDLESSAR1SE",
                "BEYONDAR1SE",
                "HUNT3RGU1DE",
            ],
        )
        # Asegurar que 25THANNIV NO perdió el '25' y que ninguna palabra de los títulos fue extraída
        self.assertIn("25THANNIV", codes)
        self.assertNotIn("THANNIV", codes)
        self.assertNotIn("RULETA", codes)
        self.assertNotIn("KAMISH", codes)
        self.assertNotIn("OSCURIDAD", codes)

    def test_deduplication_and_multi_account_protection(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "test_sla.db")
            repo = SQLiteRepository(db_path=db_path)
            acc_service = AccountService(repo=repo, default_pid=SYNTHETIC_PID_PRIMARY)

            # Agregar una segunda cuenta para probar soporte multi-cuenta y descarte global de expirados
            acc_service.upsert_account(
                pid="9999AAAA8888BBBB7777CCCC6666DDDD",
                alias="Cuenta Secundaria",
                is_active=True,
            )

            video = VideoMetadata(
                video_id="VID_001",
                title="NUEVOS CODIGOS SOLO LEVELING ARISE",
                published_at="2026-11-29",
                description="Códigos activos:\n- HUNT3RGU1DE\n- EXPIREDCODE99",
                video_url="https://www.youtube.com/watch?v=VID_001",
            )
            fake_yt = FakeVideoProvider(video)
            fake_nm = FakeCouponRedeemer(
                {
                    "HUNT3RGU1DE": ClaimStatus.SUCCESS,
                    "EXPIREDCODE99": ClaimStatus.EXPIRED,
                }
            )

            claim_service = AutoClaimService(
                repo=repo,
                video_provider=fake_yt,
                coupon_redeemer=fake_nm,
                code_delay_range=(0.0, 0.0),
                account_delay_range=(0.0, 0.0),
            )

            # 1ra ejecución:
            # - Cuenta 1 prueba HUNT3RGU1DE (SUCCESS) y EXPIREDCODE99 (EXPIRED).
            # - Cuenta 2 prueba HUNT3RGU1DE (SUCCESS), pero NO debe probar EXPIREDCODE99
            #   porque ya dio EXPIRED en la Cuenta 1 (Protección Anti-Ban de código muerto global).
            report1 = claim_service.sync_and_claim_from_youtube()
            self.assertEqual(len(report1.claims_executed), 3)
            self.assertEqual(
                fake_nm.calls,
                [
                    (SYNTHETIC_PID_PRIMARY, "HUNT3RGU1DE"),
                    (SYNTHETIC_PID_PRIMARY, "EXPIREDCODE99"),
                    ("9999AAAA8888BBBB7777CCCC6666DDDD", "HUNT3RGU1DE"),
                ],
            )
            # Debe haber reseteado la sesión al pasar de Cuenta 1 a Cuenta 2
            self.assertEqual(fake_nm.session_resets, 1)

            # 2da ejecución sobre el mismo video: 0 llamadas a Netmarble (100% bloqueado por caché local)
            fake_nm.calls.clear()
            report2 = claim_service.sync_and_claim_from_youtube()
            self.assertTrue(report2.video_was_cached)
            self.assertEqual(len(fake_nm.calls), 0)

    def test_circuit_breaker_aborts_immediately(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "test_cb.db")
            repo = SQLiteRepository(db_path=db_path)
            AccountService(repo=repo, default_pid=SYNTHETIC_PID_PRIMARY)

            video = VideoMetadata(
                video_id="VID_002",
                title="CODIGOS",
                published_at="2026-11-29",
                description="Códigos:\n- CODE111\n- CODE222\n- CODE333",
                video_url="https://www.youtube.com/watch?v=VID_002",
            )
            fake_yt = FakeVideoProvider(video)
            fake_nm = FakeCouponRedeemer(
                {
                    "CODE111": ClaimStatus.RATE_LIMITED,
                    "CODE222": ClaimStatus.SUCCESS,
                }
            )
            claim_service = AutoClaimService(
                repo=repo,
                video_provider=fake_yt,
                coupon_redeemer=fake_nm,
                code_delay_range=(0.0, 0.0),
                account_delay_range=(0.0, 0.0),
            )

            report = claim_service.sync_and_claim_from_youtube()
            self.assertTrue(report.circuit_breaker_tripped)
            # Solo intentó CODE111 y abortó CODE222 y CODE333 inmediatamente
            self.assertEqual(len(fake_nm.calls), 1)

    def test_netmarble_payload_evaluation_success_with_error_code_200(self):
        from src.infrastructure.netmarble.netmarble_client import NetmarbleClient

        # Payload real devuelto por Netmarble cuando un código como NOVUDCOUP o DALUGOPLAYNOW es válido
        payload = {
            "httpStatus": 200,
            "errorCode": 200,
            "errorMessage": "SUCCESS",
            "resultData": {"rewardTitle": "Custom Draw Ticket x10"},
        }
        res = NetmarbleClient._evaluate_netmarble_payload(
            payload, 200, "NOVUDCOUP", SYNTHETIC_PID_PRIMARY
        )
        self.assertEqual(res.status, ClaimStatus.SUCCESS)
        self.assertEqual(res.reward_name, "Ticket de Selección Personalizada x10")

        # Payload real en coreano cuando el código ya fue usado (HUNT3RGU1DE)
        used_payload = {
            "httpStatus": 400,
            "errorCode": 24004,
            "errorMessage": "해당 쿠폰의 교환 횟수를 초과하였습니다.",
        }
        res_used = NetmarbleClient._evaluate_netmarble_payload(
            used_payload, 400, "HUNT3RGU1DE", SYNTHETIC_PID_PRIMARY
        )
        self.assertEqual(res_used.status, ClaimStatus.ALREADY_USED)
        self.assertEqual(
            res_used.message,
            "Has superado el límite de canjes para este cupón (Ya fue reclamado).",
        )

        # Payload real en coreano cuando el código es incorrecto/inválido (ej. cuando lleva errorCode 24004 pero texto गलत)
        invalid_payload = {
            "httpStatus": 400,
            "errorCode": 24004,
            "errorMessage": "잘못된 쿠폰 번호입니다. 쿠폰을 다시 확인한 후 입력해 주세요.",
        }
        res_invalid = NetmarbleClient._evaluate_netmarble_payload(
            invalid_payload, 400, "FAKECODE", SYNTHETIC_PID_PRIMARY
        )
        self.assertEqual(res_invalid.status, ClaimStatus.INVALID)
        self.assertEqual(
            res_invalid.message,
            "Número de cupón incorrecto o inexistente. Por favor, verifica el código e inténtalo de nuevo.",
        )

    def test_response_translator_fallback_for_unknown_messages(self):
        from src.domain.translations import ResponseTranslator

        # Si el mensaje existe en el archivo de traducción, lo devuelve en español
        known = "이미 쿠폰을 사용하였거나, 유효기간이 지난 쿠폰입니다. 쿠폰을 다시 확인한 후 입력해 주세요"
        self.assertEqual(
            ResponseTranslator.translate_message(known),
            "Este cupón ya fue utilizado o su fecha de validez ha expirado. Verifica el código.",
        )

        # Si aparece algo nuevo que no está en el archivo de traducción, lo muestra TAL CUAL
        unknown_new_msg = "새로운 서버 점검 안내 메시지입니다 (Code 9999)"
        self.assertEqual(
            ResponseTranslator.translate_message(unknown_new_msg),
            unknown_new_msg,
        )

    def test_player_account_manager_validation_stats_and_export(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "test_accounts.db")
            repo = SQLiteRepository(db_path=db_path)
            acc_service = AccountService(repo=repo, default_pid=SYNTHETIC_PID_PRIMARY)

            # 1. Validación Anti-Ban de formato PID (debe rechazar nombres cortos o inválidos)
            with self.assertRaises(ValueError):
                acc_service.upsert_account(pid="SungJinWoo", alias="PID Malo")

            # 2. Edición completa de cuenta por ID (con migración en cascada de PID)
            initial_accounts = acc_service.list_accounts()
            self.assertEqual(len(initial_accounts), 1)
            acc_id = initial_accounts[0].id
            assert acc_id is not None

            updated = acc_service.update_account(
                account_id=acc_id,
                pid=SYNTHETIC_PID_PRIMARY,
                alias="Cuenta Monarca Principal",
                lang_cd="EN_US",
                is_active=True,
                notes="Servidor Global",
            )
            self.assertEqual(updated.alias, "Cuenta Monarca Principal")
            self.assertEqual(updated.lang_cd, "EN_US")
            self.assertEqual(updated.notes, "Servidor Global")

            # 3. Exportar e Importar JSON
            exported = acc_service.export_accounts_payload()
            self.assertEqual(exported["count"], 1)

            import_res = acc_service.import_accounts_payload(
                [
                    {
                        "pid": "11112222333344445555666677778888",
                        "alias": "Cuenta Importada F2P",
                        "lang_cd": "ES_ES",
                        "is_active": True,
                        "notes": "Secundaria",
                    },
                    {"pid": "INVALID_SHORT", "alias": "Basura"},
                ]
            )
            self.assertEqual(import_res["imported"], 1)
            self.assertEqual(import_res["skipped"], 1)

            summaries = acc_service.list_account_summaries()
            self.assertEqual(len(summaries), 2)

    def test_video_selector_when_latest_is_other_game(self):
        # 1. Validar extracción de ID desde varios formatos de URL de YouTube
        self.assertEqual(YouTubeProvider.extract_video_id("kFnJwbsXk8A"), "kFnJwbsXk8A")
        self.assertEqual(
            YouTubeProvider.extract_video_id("https://www.youtube.com/watch?v=kFnJwbsXk8A&t=30s"),
            "kFnJwbsXk8A",
        )
        self.assertEqual(YouTubeProvider.extract_video_id("https://youtu.be/kFnJwbsXk8A"), "kFnJwbsXk8A")
        self.assertEqual(YouTubeProvider.extract_video_id("https://www.youtube.com/shorts/kFnJwbsXk8A"), "kFnJwbsXk8A")
        self.assertIsNone(YouTubeProvider.extract_video_id("invalido"))
        self.assertIsNone(YouTubeProvider.extract_video_id("https://example.com/sin-video"))

        # 2. Simular canal donde el último video es de otro juego (sin códigos) y el 2do es de Solo Leveling
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "test_video_select.db")
            repo = SQLiteRepository(db_path=db_path)
            AccountService(repo=repo, default_pid=SYNTHETIC_PID_PRIMARY)

            other_game_video = VideoMetadata(
                video_id="OTHERGAME01",
                title="Saint Seiya Awakening - Nueva actualización",
                published_at="2026-12-04",
                description="Hoy analizamos al nuevo caballero dorado en Saint Seiya!",
                video_url="https://www.youtube.com/watch?v=OTHERGAME01",
            )
            sla_video = VideoMetadata(
                video_id="SLAVIDEO002",
                title="Solo Leveling Arise - Nuevos Códigos Diciembre",
                published_at="2026-12-03",
                description="(Valido hasta el 31 Diciembre)\nDECEMBERSLA\nWINTER2026\n",
                video_url="https://www.youtube.com/watch?v=SLAVIDEO002",
            )

            fake_yt = FakeVideoProvider(video=other_game_video, recent_videos=[other_game_video, sla_video])
            fake_nm = FakeCouponRedeemer(
                {"DECEMBERSLA": ClaimStatus.SUCCESS, "WINTER2026": ClaimStatus.SUCCESS}
            )

            claim_service = AutoClaimService(
                repo=repo,
                video_provider=fake_yt,
                coupon_redeemer=fake_nm,
                code_delay_range=(0.0, 0.0),
                account_delay_range=(0.0, 0.0),
            )

            recent = claim_service.list_recent_videos(limit=10, force_refresh=True)
            self.assertEqual(len(recent), 2)
            self.assertEqual(recent[0]["video_id"], "OTHERGAME01")
            self.assertEqual(recent[0]["codes_count"], 0)
            self.assertEqual(recent[1]["video_id"], "SLAVIDEO002")
            self.assertEqual(recent[1]["codes_count"], 2)
            self.assertEqual(recent[1]["pending_codes_count"], 2)

            # Analizar y reclamar específicamente el 2do video (por URL completa)
            report = claim_service.sync_and_claim_from_youtube(
                video_id_or_url="https://www.youtube.com/watch?v=SLAVIDEO002"
            )
            self.assertEqual(report.video.video_id, "SLAVIDEO002")
            self.assertEqual(report.extracted_codes, ["DECEMBERSLA", "WINTER2026"])
            self.assertEqual(len(report.claims_executed), 2)
            self.assertEqual(
                fake_nm.calls,
                [
                    (SYNTHETIC_PID_PRIMARY, "DECEMBERSLA"),
                    (SYNTHETIC_PID_PRIMARY, "WINTER2026"),
                ],
            )

            # Verificar que ahora el listado marca pending_codes_count == 0 para ese video
            recent_after = claim_service.list_recent_videos(limit=10, force_refresh=False)
            self.assertEqual(recent_after[1]["pending_codes_count"], 0)
            self.assertTrue(recent_after[1]["is_processed"])

    def test_history_search_and_autocomplete_suggestions(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "test_search.db")
            repo = SQLiteRepository(db_path=db_path)
            AccountService(repo=repo, default_pid=SYNTHETIC_PID_PRIMARY)

            video = VideoMetadata(
                video_id="VID_SEARCH",
                title="Códigos SLA",
                published_at="2026-12-05",
                description="Códigos:\n- HUNT3RGU1DE\n- WITHYOUHUNTERS\n- NOVUDCOUP\n- EXPIREDCODE1",
                video_url="https://www.youtube.com/watch?v=VID_SEARCH",
            )
            fake_yt = FakeVideoProvider(video)
            fake_nm = FakeCouponRedeemer(
                {
                    "HUNT3RGU1DE": ClaimStatus.SUCCESS,
                    "WITHYOUHUNTERS": ClaimStatus.ALREADY_USED,
                    "NOVUDCOUP": ClaimStatus.SUCCESS,
                    "EXPIREDCODE1": ClaimStatus.EXPIRED,
                }
            )
            claim_service = AutoClaimService(
                repo=repo,
                video_provider=fake_yt,
                coupon_redeemer=fake_nm,
                code_delay_range=(0.0, 0.0),
                account_delay_range=(0.0, 0.0),
            )
            claim_service.sync_and_claim_from_youtube()

            # 1. Búsqueda parcial insensible a mayúsculas/minúsculas
            hunt_results = claim_service.search_history(query="hunt")
            self.assertEqual(len(hunt_results), 2)
            found_codes = {r.coupon_code for r in hunt_results}
            self.assertEqual(found_codes, {"HUNT3RGU1DE", "WITHYOUHUNTERS"})

            # 2. Filtro combinado por estado
            success_hunt = claim_service.search_history(query="hunt", status="SUCCESS")
            self.assertEqual([r.coupon_code for r in success_hunt], ["HUNT3RGU1DE"])

            # 3. Código nuevo que no existe en historial -> lista vacía
            self.assertEqual(claim_service.search_history(query="BRANDNEWCODE99"), [])

            # 4. Sugerencias de autocompletado: prefijo ('HUNT3RGU1DE') debe ir antes que subcadena ('WITHYOUHUNTERS')
            suggestions = claim_service.suggest_codes(query="hunt")
            self.assertEqual(len(suggestions), 2)
            self.assertEqual(suggestions[0].coupon_code, "HUNT3RGU1DE")
            self.assertEqual(suggestions[0].primary_status, ClaimStatus.SUCCESS)
            self.assertEqual(suggestions[1].coupon_code, "WITHYOUHUNTERS")
            self.assertEqual(suggestions[1].primary_status, ClaimStatus.ALREADY_USED)

            # 5. Dashboard filtrado conserva estadísticas globales reales pero filtra la tabla de historial
            summary = claim_service.get_dashboard_summary(search_query="NOVUD")
            self.assertEqual(summary["stats"]["total_claims"], 4)
            self.assertEqual(summary["stats"]["success_count"], 2)
            self.assertEqual([h.coupon_code for h in summary["history"]], ["NOVUDCOUP"])

    def test_multi_account_catchup_and_pending_suggestions(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "test_catchup.db")
            repo = SQLiteRepository(db_path=db_path)
            acc_service = AccountService(repo=repo, default_pid=SYNTHETIC_PID_PRIMARY)

            # 1. Cuenta Principal reclama 3 códigos (2 activos, 1 expirado)
            video = VideoMetadata(
                video_id="VID_CATCH",
                title="Códigos",
                published_at="2026-12-05",
                description="Códigos:\n- ACTIVE01\n- ACTIVE02\n- DEADCODE3",
                video_url="https://www.youtube.com/watch?v=VID_CATCH",
            )
            fake_yt = FakeVideoProvider(video)
            fake_nm = FakeCouponRedeemer(
                {
                    "ACTIVE01": ClaimStatus.SUCCESS,
                    "ACTIVE02": ClaimStatus.ALREADY_USED,
                    "DEADCODE3": ClaimStatus.EXPIRED,
                }
            )
            claim_service = AutoClaimService(
                repo=repo,
                video_provider=fake_yt,
                coupon_redeemer=fake_nm,
                code_delay_range=(0.0, 0.0),
                account_delay_range=(0.0, 0.0),
            )
            claim_service.sync_and_claim_from_youtube()
            fake_nm.calls.clear()

            # 2. Se agrega una nueva Cuenta B
            acc_b = acc_service.upsert_account(
                pid="1111AAAA2222BBBB3333CCCC4444DDDD",
                alias="Cuenta B",
                is_active=True,
            )

            # Verificar que AccountSummary detecta exactamente 2 códigos pendientes para Cuenta B (excluye DEADCODE3)
            summaries = {s.account.pid: s for s in acc_service.list_account_summaries()}
            self.assertEqual(summaries[SYNTHETIC_PID_PRIMARY].pending_known_codes_count, 0)
            self.assertEqual(summaries[acc_b.pid].pending_known_codes_count, 2)

            # Verificar que suggest_codes informa en qué cuenta activa sigue pendiente cada código
            sug_active = claim_service.suggest_codes(query="ACTIVE01")
            self.assertEqual(sug_active[0].active_accounts_total, 2)
            self.assertEqual(sug_active[0].active_accounts_pending, ["Cuenta B"])

            sug_dead = claim_service.suggest_codes(query="DEADCODE3")
            self.assertEqual(sug_dead[0].active_accounts_pending, [])

            # 3. Ejecutar "Poner al día" solo para Cuenta B
            report = claim_service.catch_up_account_with_known_codes(acc_b.pid)
            self.assertEqual(set(report.extracted_codes), {"ACTIVE01", "ACTIVE02"})
            self.assertEqual(len(fake_nm.calls), 2)
            self.assertTrue(all(pid == acc_b.pid for pid, _ in fake_nm.calls))
            self.assertNotIn((acc_b.pid, "DEADCODE3"), fake_nm.calls)

            # 4. Después de poner al día, Cuenta B tiene 0 pendientes y suggest_codes ya no lista pendientes
            summaries_after = {s.account.pid: s for s in acc_service.list_account_summaries()}
            self.assertEqual(summaries_after[acc_b.pid].pending_known_codes_count, 0)
            sug_after = claim_service.suggest_codes(query="ACTIVE01")
            self.assertEqual(sug_after[0].active_accounts_pending, [])

    def test_rbac_admin_player_auth_and_ownership_isolation(self):
        from src.application.auth_service import AuthService
        from src.domain.rbac import AuthenticationError, AuthorizationError, Role
        from src.infrastructure.security.jwt_provider import HmacJwtProvider
        from src.infrastructure.security.password_hasher import PBKDF2PasswordHasher

        # 1. Validar Hasher PBKDF2 y JWT HS256 (100% stdlib)
        hasher = PBKDF2PasswordHasher(iterations=10_000)
        h1 = hasher.hash_password("mi_clave_secreta")
        h2 = hasher.hash_password("mi_clave_secreta")
        self.assertNotEqual(h1, h2)  # Sal aleatoria distinta cada vez
        self.assertTrue(hasher.verify_password("mi_clave_secreta", h1))
        self.assertFalse(hasher.verify_password("clave_incorrecta", h1))

        jwt_provider = HmacJwtProvider(secret_key="super_secret_test_key_for_hs256")
        tok = jwt_provider.create_token({"sub": "1", "role": "ADMIN"}, ttl_seconds=120)
        decoded = jwt_provider.verify_token(tok)
        self.assertIsNotNone(decoded)
        self.assertEqual(decoded["sub"], "1")
        # Token alterado debe ser rechazado
        self.assertIsNone(jwt_provider.verify_token(tok[:-3] + "XYZ"))

        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "test_rbac.db")
            repo = SQLiteRepository(db_path=db_path)
            auth_service = AuthService(
                repo=repo,
                password_hasher=hasher,
                token_provider=jwt_provider,
                default_admin_username="admin",
                default_admin_password="admin_password_123",
            )
            acc_service = AccountService(repo=repo, default_pid=SYNTHETIC_PID_PRIMARY)

            # 2. Login del ADMIN y creación de un usuario PLAYER ('juan')
            with self.assertRaises(AuthenticationError):
                auth_service.login("admin", "mal_password")

            admin_login = auth_service.login("admin", "admin_password_123")
            admin_actor = auth_service.resolve_actor_from_token(admin_login["token"])
            assert admin_actor is not None
            self.assertEqual(admin_actor.role, Role.ADMIN)

            juan_info = auth_service.create_user(admin_actor, "juan", "juan_pass_123", "PLAYER")
            self.assertEqual(juan_info["role"], "PLAYER")

            juan_login = auth_service.login("juan", "juan_pass_123")
            juan_actor = auth_service.resolve_actor_from_token(juan_login["token"])
            assert juan_actor is not None
            self.assertEqual(juan_actor.role, Role.PLAYER)

            # 3. PLAYER NO puede gestionar usuarios ni leer auditoría
            with self.assertRaises(AuthorizationError):
                auth_service.list_users(juan_actor)
            with self.assertRaises(AuthorizationError):
                auth_service.list_audit_logs(juan_actor)

            # 4. Aislamiento estricto por propietario (Ownership):
            # Juan agrega su propio PID y NO ve el PID del ADMIN
            juan_acc = acc_service.upsert_account(
                pid="AAAA1111BBBB2222CCCC3333DDDD4444",
                alias="Cuenta de Juan",
                actor=juan_actor,
            )
            self.assertEqual(juan_acc.owner_user_id, juan_actor.user_id)

            juan_visible = acc_service.list_accounts(actor=juan_actor)
            self.assertEqual([a.pid for a in juan_visible], ["AAAA1111BBBB2222CCCC3333DDDD4444"])

            admin_visible = acc_service.list_accounts(actor=admin_actor)
            self.assertEqual(len(admin_visible), 2)

            # Juan NO puede editar, pausar, borrar ni sobrescribir la cuenta del ADMIN
            with self.assertRaises(AuthorizationError):
                acc_service.upsert_account(pid=SYNTHETIC_PID_PRIMARY, alias="Robada", actor=juan_actor)
            with self.assertRaises(AuthorizationError):
                acc_service.set_account_active(SYNTHETIC_PID_PRIMARY, False, actor=juan_actor)
            with self.assertRaises(AuthorizationError):
                acc_service.remove_account(SYNTHETIC_PID_PRIMARY, actor=juan_actor)

            # 5. Al ejecutar canjes como PLAYER, SOLO se canjea en la cuenta de Juan (0 peticiones a la del ADMIN)
            video = VideoMetadata(
                video_id="VID_RBAC",
                title="Códigos",
                published_at="2026-12-05",
                description="Códigos:\n- RBACCODE01",
                video_url="https://www.youtube.com/watch?v=VID_RBAC",
            )
            fake_yt = FakeVideoProvider(video)
            fake_nm = FakeCouponRedeemer({"RBACCODE01": ClaimStatus.SUCCESS})
            claim_service = AutoClaimService(
                repo=repo,
                video_provider=fake_yt,
                coupon_redeemer=fake_nm,
                code_delay_range=(0.0, 0.0),
                account_delay_range=(0.0, 0.0),
            )

            claim_service.sync_and_claim_from_youtube(actor=juan_actor)
            self.assertEqual(fake_nm.calls, [("AAAA1111BBBB2222CCCC3333DDDD4444", "RBACCODE01")])

            # Juan tampoco puede hacer catch-up sobre la cuenta del ADMIN
            with self.assertRaises(AuthorizationError):
                claim_service.catch_up_account_with_known_codes(
                    SYNTHETIC_PID_PRIMARY, actor=juan_actor
                )

            # 6. Verificar que el ADMIN tiene auditoría registrada
            audits = auth_service.list_audit_logs(admin_actor)
            self.assertGreaterEqual(len(audits), 3)

    def test_no_default_account_created_without_default_pid(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "test_no_default.db")
            repo = SQLiteRepository(db_path=db_path)
            acc_service = AccountService(repo=repo, default_pid=None)
            self.assertEqual(acc_service.list_accounts(only_active=False), [])

            # También si SLA_DEFAULT_PID es inválido, no debe registrarse ni fallar el arranque
            acc_service_invalid = AccountService(repo=repo, default_pid="INVALID_PID")
            self.assertEqual(acc_service_invalid.list_accounts(only_active=False), [])

    def test_domain_exceptions_hierarchy_and_service_errors(self):
        from src.domain import exceptions as dom_exc
        from src.domain import rbac as dom_rbac

        self.assertIs(dom_rbac.AuthenticationError, dom_exc.AuthenticationError)
        self.assertIs(dom_rbac.AuthorizationError, dom_exc.AuthorizationError)
        for cls in (
            dom_exc.ValidationError,
            dom_exc.NotFoundError,
            dom_exc.ConflictError,
            dom_exc.AuthenticationError,
            dom_exc.AuthorizationError,
        ):
            self.assertTrue(issubclass(cls, dom_exc.DomainError))

        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "test_exc.db")
            repo = SQLiteRepository(db_path=db_path)
            acc_service = AccountService(repo=repo, default_pid=SYNTHETIC_PID_PRIMARY)
            second = acc_service.upsert_account(
                pid="11112222333344445555666677778888",
                alias="Secundaria",
            )
            assert second.id is not None

            with self.assertRaises(dom_exc.ValidationError):
                acc_service.upsert_account(pid="BAD_PID", alias="Mala")
            with self.assertRaises(dom_exc.NotFoundError):
                acc_service.update_account(account_id=99999, pid=SYNTHETIC_PID_PRIMARY, alias="NoExiste")
            with self.assertRaises(dom_exc.ConflictError):
                acc_service.update_account(account_id=second.id, pid=SYNTHETIC_PID_PRIMARY, alias="Duplicada")

    def test_scheduler_loop_survives_unexpected_exception(self):
        from src.application.scheduler_service import SchedulerService

        class FailingClaimService:
            def __init__(self) -> None:
                self.is_running = False
                self.calls = 0

            def sync_and_claim_from_youtube(self, force_recheck_video: bool = False):
                self.calls += 1
                if self.calls == 1:
                    raise RuntimeError("Fallo transitorio simulado")
                scheduler.stop()

        fake_claim = FailingClaimService()
        scheduler = SchedulerService(claim_service=fake_claim, interval_hours=1.0, jitter_minutes=0.0)
        scheduler.enabled = True
        scheduler._schedule_next_timestamp = lambda: 0.0  # type: ignore[method-assign]
        scheduler._loop()

        self.assertEqual(fake_claim.calls, 2)
        self.assertFalse(scheduler.enabled)


if __name__ == "__main__":
    unittest.main()
