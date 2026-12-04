from django.conf import settings
from django.test import SimpleTestCase
from django.urls import Resolver404, resolve

from turtlenest.debugtools import debug_toolbar_enabled


class DebugToolbarGateTests(SimpleTestCase):
    def test_only_local_development(self):
        self.assertTrue(debug_toolbar_enabled(True, False, "development", installed=True))

    def test_off_without_debug(self):
        self.assertFalse(debug_toolbar_enabled(False, False, "development", installed=True))

    def test_off_outside_development(self):
        for env in ["production", "staging", "", "Development"]:
            with self.subTest(env=env):
                self.assertFalse(debug_toolbar_enabled(True, False, env, installed=True))

    def test_off_in_tests(self):
        self.assertFalse(debug_toolbar_enabled(True, True, "development", installed=True))

    def test_off_when_not_installed(self):
        self.assertFalse(debug_toolbar_enabled(True, False, "development", installed=False))


class DebugRoutesTests(SimpleTestCase):
    def test_toolbar_not_loaded(self):
        self.assertFalse(settings.ENABLE_DEBUG_TOOLBAR)
        self.assertNotIn("debug_toolbar", settings.INSTALLED_APPS)
        self.assertNotIn("debug_toolbar.middleware.DebugToolbarMiddleware", settings.MIDDLEWARE)

    def test_debug_routes_not_mounted(self):
        for path in ["/__debug__/render_panel/", "/__reload__/events/"]:
            with self.subTest(path=path):
                try:
                    match = resolve(path)
                except Resolver404:
                    continue
                self.assertNotIn("debug_toolbar", match.func.__module__)
                self.assertNotIn("browser_reload", match.func.__module__)
