from types import SimpleNamespace
from unittest.mock import patch

from django.http import HttpResponseRedirect
from django.test import RequestFactory, SimpleTestCase
from django.urls import reverse

from corptools import app_settings, views


class CorporationTokenScopeTests(SimpleTestCase):
    @patch("corptools.views._check_callback", return_value=None)
    @patch("corptools.views.sso_redirect", return_value=HttpResponseRedirect("/sso/"))
    def test_tracking_and_industry_jobs_are_required_and_optional_scopes_are_per_request(
        self, sso_redirect, _check_callback
    ):
        factory = RequestFactory()
        url = reverse("corptools:add_corp_options")
        mandatory_scopes = (
            app_settings._corp_scopes_base
            + app_settings._corp_scopes_tracking
            + app_settings._corp_scopes_industry_jobs
        )

        for options, additional_scopes in [
            ({"a": "on", "t": "false", "i": "false"}, app_settings._corp_scopes_assets),
            ({"w": "on"}, app_settings._corp_scopes_wallets),
            ({}, []),
        ]:
            with self.subTest(options=options):
                request = factory.get(url, options)
                request.user = SimpleNamespace(is_authenticated=True)
                self.assertEqual(views.add_corp_section(request).status_code, 302)
                sso_redirect.assert_called_with(
                    request, scopes=mandatory_scopes + additional_scopes
                )
                self.assertEqual(
                    sso_redirect.call_args.kwargs["scopes"].count(
                        "esi-industry.read_corporation_jobs.v1"
                    ),
                    1,
                )
