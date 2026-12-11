import os
import ssl
import unittest
from unittest.mock import patch

from src.infrastructure.security import tls_trust


class TestSystemTlsTrust(unittest.TestCase):
    """Pruebas unitarias para la configuración segura de confianza TLS del sistema."""

    def setUp(self) -> None:
        tls_trust._tls_trust_configured = False

    def tearDown(self) -> None:
        tls_trust._tls_trust_configured = False

    def _clean_env(self, **overrides: str) -> dict[str, str]:
        base = {
            k: v
            for k, v in os.environ.items()
            if k not in (
                "SLA_USE_SYSTEM_CERTS",
                "SSL_CERT_FILE",
                "SSL_CERT_DIR",
                "REQUESTS_CA_BUNDLE",
                "CURL_CA_BUNDLE",
            )
        }
        base.update(overrides)
        return base

    def test_enables_system_certs_by_default_and_is_idempotent(self) -> None:
        calls = 0

        def fake_injector() -> None:
            nonlocal calls
            calls += 1

        with patch.dict(os.environ, self._clean_env(), clear=True):
            first = tls_trust.configure_system_tls_trust(injector=fake_injector)
            second = tls_trust.configure_system_tls_trust(injector=fake_injector)

        self.assertTrue(first)
        self.assertTrue(second)
        self.assertEqual(calls, 1)

    def test_disabled_when_env_flag_is_false(self) -> None:
        called = False

        def fake_injector() -> None:
            nonlocal called
            called = True

        with patch.dict(
            os.environ,
            self._clean_env(SLA_USE_SYSTEM_CERTS="false"),
            clear=True,
        ):
            result = tls_trust.configure_system_tls_trust(injector=fake_injector)

        self.assertFalse(result)
        self.assertFalse(called)
        self.assertFalse(tls_trust._tls_trust_configured)

    def test_respects_custom_ca_bundle_env_vars(self) -> None:
        for var_name in ("REQUESTS_CA_BUNDLE", "SSL_CERT_FILE"):
            called = False

            def fake_injector() -> None:
                nonlocal called
                called = True

            with self.subTest(var_name=var_name):
                tls_trust._tls_trust_configured = False
                with patch.dict(
                    os.environ,
                    self._clean_env(**{var_name: "/ruta/ca-corporativa.pem"}),
                    clear=True,
                ):
                    result = tls_trust.configure_system_tls_trust(injector=fake_injector)

                self.assertFalse(result)
                self.assertFalse(called)

    def test_handles_injector_exception_safely(self) -> None:
        def failing_injector() -> None:
            raise RuntimeError("Fallo simulado de almacén")

        with patch.dict(os.environ, self._clean_env(), clear=True):
            result = tls_trust.configure_system_tls_trust(injector=failing_injector)

        self.assertFalse(result)
        self.assertFalse(tls_trust._tls_trust_configured)

    def test_truststore_context_enforces_strict_verification(self) -> None:
        import truststore

        ctx = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(ctx.check_hostname)


if __name__ == "__main__":
    unittest.main()
