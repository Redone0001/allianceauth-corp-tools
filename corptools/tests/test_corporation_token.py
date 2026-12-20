from types import SimpleNamespace
from unittest.mock import patch

from django.http import HttpResponseRedirect
from django.test import RequestFactory, SimpleTestCase
from django.urls import reverse

from corptools import app_settings, views


class CorporationTokenScopeTests(SimpleTestCase):
    @patch("corptools.views._check_callback", return_value=None)
    @patch("corptools.views.sso_redirect", return_value=HttpResponseRedirect("/sso/"))
    def test_member_tracking_is_required_and_optional_scopes_are_per_request(
        self, sso_redirect, _check_callback
    ):
        factory = RequestFactory()
        url = reverse("corptools:add_corp_options")
        mandatory_scopes = app_settings._corp_scopes_base + app_settings._corp_scopes_tracking

        for options, additional_scopes in [
            ({"a": "on", "t": "false"}, app_settings._corp_scopes_assets),
            ({}, []),
        ]:
            with self.subTest(options=options):
                request = factory.get(url, options)
                request.user = SimpleNamespace(is_authenticated=True)
                self.assertEqual(views.add_corp_section(request).status_code, 302)
                sso_redirect.assert_called_with(
                    request, scopes=mandatory_scopes + additional_scopes
                )
