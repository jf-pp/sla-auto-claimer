import logging
import logging.config
from pathlib import Path
import unittest

import uvicorn.config

import main


class TestDashboardPollingAndLogging(unittest.TestCase):
    """Pruebas unitarias para el filtro de logs de polling y el polling adaptativo del dashboard."""

    @staticmethod
    def _make_access_record(args) -> logging.LogRecord:
        return logging.LogRecord(
            name="uvicorn.access",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg='%s - "%s %s HTTP/%s" %d',
            args=args,
            exc_info=None,
        )

    def test_filter_suppresses_successful_dashboard_polling(self) -> None:
        log_filter = main.DashboardPollingLogFilter()
        self.assertFalse(
            log_filter.filter(
                self._make_access_record(("127.0.0.1:12345", "GET", "/api/dashboard", "1.1", 200))
            )
        )
        self.assertFalse(
            log_filter.filter(
                self._make_access_record(("127.0.0.1:12345", "GET", "/api/dashboard?q=CODE", "1.1", 200))
            )
        )

    def test_filter_preserves_errors_and_other_endpoints(self) -> None:
        log_filter = main.DashboardPollingLogFilter()
        cases = (
            ("127.0.0.1:12345", "GET", "/api/dashboard", "1.1", 401),
            ("127.0.0.1:12345", "GET", "/api/dashboard", "1.1", 500),
            ("127.0.0.1:12345", "POST", "/api/claims/sync", "1.1", 200),
            ("127.0.0.1:12345", "GET", "/api/youtube/videos?limit=15&refresh=true", "1.1", 200),
            ("mensaje sin formato estándar",),
        )
        for args in cases:
            with self.subTest(args=args):
                self.assertTrue(log_filter.filter(self._make_access_record(args)))

    def test_build_uvicorn_log_config_registers_filter_validly(self) -> None:
        original_filters = dict(uvicorn.config.LOGGING_CONFIG.get("filters", {}))
        original_access_filters = list(
            uvicorn.config.LOGGING_CONFIG.get("loggers", {}).get("uvicorn.access", {}).get("filters", [])
        )

        config = main._build_uvicorn_log_config()
        self.assertIn("suppress_dashboard_polling", config["filters"])
        self.assertIn("suppress_dashboard_polling", config["loggers"]["uvicorn.access"]["filters"])

        # Verificar que dictConfig acepta la configuración generada sin mutar el diccionario global
        logging.config.dictConfig(config)
        self.assertEqual(dict(uvicorn.config.LOGGING_CONFIG.get("filters", {})), original_filters)
        self.assertEqual(
            list(uvicorn.config.LOGGING_CONFIG.get("loggers", {}).get("uvicorn.access", {}).get("filters", [])),
            original_access_filters,
        )

    def test_frontend_uses_adaptive_visibility_aware_polling(self) -> None:
        template_path = Path(__file__).resolve().parent.parent / "src" / "presentation" / "web" / "templates" / "index.html"
        html = template_path.read_text(encoding="utf-8")

        self.assertNotIn("setInterval(fetchDashboard", html)
        for expected in (
            "DASHBOARD_POLL_ACTIVE_MS",
            "DASHBOARD_POLL_IDLE_MS",
            "visibilitychange",
            "scheduleNextDashboardPoll",
        ):
            self.assertIn(expected, html)


if __name__ == "__main__":
    unittest.main()
