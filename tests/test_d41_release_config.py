# tests/test_d41_release_config.py

from unittest import TestCase
from unittest.mock import patch

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials
from fastapi.testclient import TestClient
from pydantic import ValidationError

from config.settings import LOCAL_ORIGINS, Settings


def configuration(**overrides):
    return Settings(
        _env_file=None,
        **{
            "ENV": "local",
            "FRONTEND_ORIGIN": "",
            "CORS_ALLOWED_ORIGINS": "",
            "ENABLE_DEBUG_ROUTES": False,
            "SUPABASE_URL": "https://fixture.supabase.co",
            "SUPABASE_SECRET_KEY": "sb_" + "secret_" + "fixture",
            "SUPABASE_PUBLISHABLE_KEY": "sb_" + "publishable_" + "fixture",
            "ANALYSIS_FEEDBACK_SECRET": "a" * 64,
            **overrides,
        },
    )


def deployed_configuration(**overrides):
    return configuration(**{
        "ENV": "production",
        "FRONTEND_ORIGIN": "https://app.example.com",
        **overrides,
    })


class TestReleaseConfiguration(TestCase):
    def test_local_defaults_preserved_debug_off(self):
        config = configuration()
        self.assertEqual(config.frontend_origin, "http://www.localhost:5173")
        self.assertEqual(set(config.cors_origins), set(LOCAL_ORIGINS))
        self.assertFalse(config.debug_routes_enabled)

    def test_local_debug_requires_opt_in(self):
        for env in ("local", "dev", "development"):
            with self.subTest(env=env):
                config = configuration(ENV=env, ENABLE_DEBUG_ROUTES=True)
                self.assertTrue(config.debug_routes_enabled)

    def test_production_requires_frontend_origin(self):
        for env in ("production", "prod", "staging"):
            with self.subTest(env=env):
                with self.assertRaises(ValidationError):
                    configuration(ENV=env)

    def test_unsafe_deployment_origins_rejected(self):
        for origin in (
            "*", "http://app.example.com", "https://localhost:5173",
            "https://127.0.0.1", "https://192.168.1.5", "https://[::1]",
            "https://www.localhost", "https://app.local",
            "https://*.example.com", "https://app.example.com/path",
            "https://user:password@app.example.com",
            "https://@app.example.com", "https://app.example.com?x=1",
            "https://app.example.com#x", "https://app.example.com:bad",
            "https://app.example.com:0", "https://app.example.com\\evil",
            "https://app.example.com./", "//app.example.com",
        ):
            with self.subTest(origin=origin):
                with self.assertRaises(ValidationError):
                    deployed_configuration(FRONTEND_ORIGIN=origin)

    def test_production_normalizes_only_explicit_origins(self):
        config = deployed_configuration(
            FRONTEND_ORIGIN="https://APP.example.com:443/",
            CORS_ALLOWED_ORIGINS=(
                "https://www.example.com, https://app.example.com/"
            ),
        )
        self.assertEqual(config.frontend_origin, "https://app.example.com")
        self.assertEqual(config.cors_origins, [
            "https://app.example.com", "https://www.example.com",
        ])
        self.assertFalse(set(config.cors_origins) & set(LOCAL_ORIGINS))

    def test_unsafe_extra_cors_origins_rejected(self):
        for origin in ("*", "http://localhost:5173", "https://evil.example.com/path"):
            with self.subTest(origin=origin):
                with self.assertRaises(ValidationError):
                    deployed_configuration(CORS_ALLOWED_ORIGINS=origin)

    def test_production_cannot_enable_debug(self):
        for env in ("production", "prod", "staging", "test", "testing"):
            with self.subTest(env=env):
                with self.assertRaises(ValidationError):
                    deployed_configuration(ENV=env, ENABLE_DEBUG_ROUTES=True)

    def test_unknown_environment_fails_closed(self):
        with self.assertRaises(ValidationError):
            configuration(ENV="prodution")

    def test_actual_cors_middleware_explicit_allowlist(self):
        app = FastAPI()
        app.add_middleware(
            CORSMiddleware,
            allow_origins=deployed_configuration().cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )
        client = TestClient(app)
        for origin, allowed in (
            ("https://app.example.com", True),
            ("https://other.example.com", False),
            ("http://localhost:5173", False),
            ("null", False),
        ):
            with self.subTest(origin=origin):
                response = client.options(
                    "/fixture",
                    headers={"Origin": origin, "Access-Control-Request-Method": "POST"},
                )
                if allowed:
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.headers["access-control-allow-origin"], origin)
                else:
                    self.assertEqual(response.status_code, 400)
                    self.assertNotIn("access-control-allow-origin", response.headers)

    def test_debug_route_not_registered_outside_opted_in_local(self):
        from routers import zen_art

        for config in (configuration(), deployed_configuration()):
            with self.subTest(env=config.ENV):
                app = FastAPI()
                app.include_router(zen_art.configured_router(config), prefix="/zen-art")
                with patch.object(zen_art, "get_supabase") as db:
                    response = TestClient(app).post("/zen-art/debug/add-fragment")
                    self.assertEqual(response.status_code, 404)
                    db.assert_not_called()
                paths = app.openapi()["paths"]
                self.assertIn("/zen-art/gallery", paths)
                self.assertIn("/zen-art/capsule/draw", paths)
                self.assertNotIn("/zen-art/debug/add-fragment", paths)

        app = FastAPI()
        app.include_router(
            zen_art.configured_router(configuration(ENABLE_DEBUG_ROUTES=True)),
            prefix="/zen-art",
        )
        self.assertIn("/zen-art/debug/add-fragment", app.openapi()["paths"])

    def test_password_recovery_redirect_uses_configured_origin(self):
        from routers import auth

        with patch.object(auth, "settings", deployed_configuration()), patch.object(
            auth.httpx, "post", return_value=httpx.Response(200, json={})
        ) as post:
            result = auth.request_password_recovery(auth.RecoveryRequest(email="fixture@example.com"))
            self.assertEqual(result, {"sent": True})
            self.assertEqual(
                post.call_args.kwargs["params"],
                {"redirect_to": "https://app.example.com/reset-password"},
            )

    def test_email_change_redirect_uses_configured_origin(self):
        from routers import user

        with patch.object(user, "settings", deployed_configuration()), patch.object(
            user, "verify_current_password"
        ) as verify, patch.object(user, "update_auth_user") as update:
            result = user.change_email(
                user.EmailChangeRequest(email="new@example.com", current_password="fixture"),
                {"auth_uid": "fixture", "email": "old@example.com"},
                HTTPAuthorizationCredentials(scheme="Bearer", credentials="fixture"),
            )
            verify.assert_called_once()
            update.assert_called_once_with(
                "fixture", {"email": "new@example.com"},
                redirect_to="https://app.example.com/login",
            )
            self.assertEqual(result, {"confirmation_required": True})
