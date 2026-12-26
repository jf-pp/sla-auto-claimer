import os
from pathlib import Path
import tempfile
import unittest
from typing import Callable, List, Optional

from src.application.account_service import AccountService
from src.application.claim_service import AutoClaimService
from src.domain.code_extractor import CodeExtractor
from src.domain.entities import ClaimStatus, PlayerAccount, RedeemResult, VideoMetadata
from src.domain.ports import ICouponRedeemer, IVideoProvider
from src.infrastructure.database.sqlite_repo import SQLiteRepository

SYNTHETIC_PID = "00001111222233334444555566667777"


class _StubVideoProvider(IVideoProvider):
    def __init__(self, video: VideoMetadata) -> None:
        self.video = video

    def get_latest_video(self) -> Optional[VideoMetadata]:
        return self.video

    def get_recent_videos(self, limit: int = 15) -> List[VideoMetadata]:
        return [self.video][:limit]

    def get_video_by_id_or_url(self, video_ref: str) -> Optional[VideoMetadata]:
        return self.video


class _RecordingCouponRedeemer(ICouponRedeemer):
    def __init__(self) -> None:
        self.calls: List[tuple[str, str]] = []

    def reset_session(self) -> None:
        return None

    def redeem_code(
        self,
        account: PlayerAccount,
        coupon_code: str,
        on_progress: Optional[Callable[[str], None]] = None,
    ) -> RedeemResult:
        self.calls.append((account.pid, coupon_code))
        return RedeemResult(
            coupon_code=coupon_code,
            account_pid=account.pid,
            status=ClaimStatus.SUCCESS,
            reward_name="1000 Piedras de Esencia",
            message="OK",
        )


class TestCodeExtractorScoringAndReview(unittest.TestCase):
    """Pruebas unitarias para formato con '_', scoring de confianza y revisión manual."""

    def test_real_description_with_2026_year3nd_extracts_all_10_codes(self) -> None:
        real_description = """
        Solo Leveling Arise. Tenemos las notas del desarrollador donde tenemos NUEVO CODIGO! además de lo que se viene en este update. Cómo funcionan los strikers ahora? Nueva Estatua! Nuevas Bendiciones! Nuevas Runas! y mucho más!
        Obtiene tus 1000 esencias gratis: https://forum.netmarble.com/slv_en/view/34/111587

        💠💠VOLVIO EL PARTNER PLUS CON CODIGOS GRATIS!: https://creator.netmarble.com/en/sololv/ranking/nomidor
        ☀️Mi canal Secundario de Gameplays☀️: @SantuarioGaming777
        NUEVA RULETA DIARIA/SEMANAL: https://slvshop.netmarble.com/en/item

        (Válido hasta el 13 de Enero)
        2026_YEAR3ND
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

        ⚠️ Quieres más contenido interesante? Mira estos videos!
        🔥 GUIA COMPLETA UPDATE NOVIEMBRE: https://www.youtube.com/watch?v=HR7a4z8_9F8
        😱 GUIA ARMAS DE KAMISH: https://www.youtube.com/watch?v=M2cKvAk1UFM
        🍃GUIA THALIA DE ROSSI: https://www.youtube.com/watch?v=Pp1KGERDXp8
        💦GUIA JEFE GREMIO FUEGO OSCURIDAD: https://www.youtube.com/watch?v=MtzHDxrdve8

        📌 Capítulos del Video:
        00:00 Intro y nuevo código
        01:54 Cambio de Rol de Unidades

        🚩 Publicidad/Contacto: nomidor.tactics@gmail.com
        🔵 Comunidad de Discord: https://discord.gg/Nomidor
        #SoloLevelingArise #CruisingIntoTheHolidays #Jinwoo
        Canjea Codigos si tienes APPLE: https://coupon.netmarble.com/sololv
        """
        high_codes, review_candidates = CodeExtractor.analyze_description(real_description)
        self.assertEqual(
            high_codes,
            [
                "2026_YEAR3ND",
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
        self.assertEqual(review_candidates, [])

    def test_coupon_format_validation_for_underscores_and_hyphens(self) -> None:
        self.assertTrue(CodeExtractor.is_valid_coupon_format("2026_YEAR3ND"))
        self.assertTrue(CodeExtractor.is_valid_coupon_format("HAPPY_NEW_YEAR_2027"))

        for invalid in ("_LEADING", "TRAILING_", "DOUBLE__UNDER", "2026_12_11", "ES_ES", "PT_BR", "00112233445566778899AABBCCDDEEFF"):
            with self.subTest(invalid=invalid):
                self.assertFalse(CodeExtractor.is_valid_coupon_format(invalid))

        self.assertFalse(CodeExtractor.is_valid_coupon_format("WINTER-2027", allow_hyphen=False))
        self.assertTrue(CodeExtractor.is_valid_coupon_format("WINTER-2027", allow_hyphen=True))

    def test_multiple_section_headers_do_not_truncate_over_25_codes(self) -> None:
        first_batch = "\n".join(f"SLA_CODE_{i:02d}" for i in range(1, 16))
        second_batch = "\n".join(f"HOLIDAY_{i:02d}X" for i in range(16, 30))
        desc = f"(Válido hasta el 13 de Enero)\n{first_batch}\n(Valido hasta el 16 Diciembre)\n{second_batch}\n"

        codes = CodeExtractor.extract_codes(desc)
        self.assertEqual(len(codes), 29)
        self.assertIn("SLA_CODE_01", codes)
        self.assertIn("HOLIDAY_29X", codes)

    def test_tolerant_section_extraction_for_labeled_and_comma_lists(self) -> None:
        desc = """
        Códigos activos:
        Código: BONUS_2026
        CODE111, CODE222
        """
        codes = CodeExtractor.extract_codes(desc)
        self.assertEqual(codes, ["BONUS_2026", "CODE111", "CODE222"])

    def test_review_candidates_never_auto_redeemed_and_allowed_manually(self) -> None:
        desc = """
        Hoy revisamos las notas del parche y el evento EXTRA2027CODE disponible en el livestream.
        (Válido hasta el 13 de Enero)
        2026_YEAR3ND
        WINTER-2027
        """
        high_codes, review_candidates = CodeExtractor.analyze_description(desc)
        self.assertEqual(high_codes, ["2026_YEAR3ND"])

        review_by_code = {c.code: c for c in review_candidates}
        self.assertEqual(set(review_by_code.keys()), {"WINTER-2027", "EXTRA2027CODE"})
        for cand in review_candidates:
            self.assertEqual(cand.tier, "REVIEW")
            self.assertGreaterEqual(cand.confidence, CodeExtractor.REVIEW_CONFIDENCE_THRESHOLD)
            self.assertLess(cand.confidence, CodeExtractor.HIGH_CONFIDENCE_THRESHOLD)

        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "test_scoring.db")
            repo = SQLiteRepository(db_path=db_path)
            AccountService(repo=repo, default_pid=SYNTHETIC_PID)

            video = VideoMetadata(
                video_id="VID_SCORE01",
                title="Notas y códigos",
                published_at="2026-12-11",
                description=desc,
                video_url="https://www.youtube.com/watch?v=VID_SCORE01",
            )
            fake_yt = _StubVideoProvider(video)
            fake_nm = _RecordingCouponRedeemer()
            claim_service = AutoClaimService(
                repo=repo,
                video_provider=fake_yt,
                coupon_redeemer=fake_nm,
                code_delay_range=(0.0, 0.0),
                account_delay_range=(0.0, 0.0),
            )

            report = claim_service.sync_and_claim_from_youtube()
            self.assertEqual(report.extracted_codes, ["2026_YEAR3ND"])
            self.assertEqual(fake_nm.calls, [(SYNTHETIC_PID, "2026_YEAR3ND")])

            recent = claim_service.list_recent_videos(limit=5, force_refresh=True)
            self.assertEqual(recent[0]["review_candidates_count"], 2)
            self.assertEqual(
                {c["code"] for c in recent[0]["review_candidates"]},
                {"WINTER-2027", "EXTRA2027CODE"},
            )

            stored_last = repo.get_last_processed_video()
            self.assertIsNotNone(stored_last)
            assert stored_last is not None
            self.assertEqual(stored_last.extracted_codes, ["2026_YEAR3ND"])
            self.assertEqual({c.code for c in stored_last.review_candidates}, {"WINTER-2027", "EXTRA2027CODE"})

            fake_nm.calls.clear()
            manual_report = claim_service.redeem_manual_codes(["WINTER-2027"])
            self.assertEqual(manual_report.extracted_codes, ["WINTER-2027"])
            self.assertEqual(fake_nm.calls, [(SYNTHETIC_PID, "WINTER-2027")])

    def test_frontend_template_includes_manual_review_ui_and_updated_validation(self) -> None:
        html_path = Path(__file__).resolve().parent.parent / "src" / "presentation" / "web" / "templates" / "index.html"
        html = html_path.read_text(encoding="utf-8")

        for marker in (
            "videoReviewCandidatesBox",
            "videoReviewCandidatesList",
            "approveReviewCandidate",
            "loadCandidateIntoManualInput",
            "[_-]",
        ):
            self.assertIn(marker, html)


if __name__ == "__main__":
    unittest.main()
