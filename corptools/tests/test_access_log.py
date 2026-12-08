from django.contrib.auth.models import Group, Permission

from allianceauth.groupmanagement.models import GroupRequest

from corptools.access_log import logger

from . import CorptoolsTestCase


class TestAuditAccessLog(CorptoolsTestCase):
    def setUp(self):
        super().setUp()
        self.user1.user_permissions.add(Permission.objects.get_by_natural_key(
            "view_characteraudit", "corptools", "characteraudit",
        ))
        self.client.force_login(self.user1)

    def assert_access_entry(self, captured, event, path):
        self.assertEqual([record.getMessage() for record in captured.records], [
            f"event={event} user_id={self.user1.pk} username={self.user1.username!r} path={path!r}",
        ])

    def test_direct_page_request_logs_the_path_without_query_parameters(self):
        path = "/audit/r/0/account/skills"
        with self.assertLogs(logger, level="INFO") as captured:
            response = self.client.get(path, {"filter": "private-value"})
        self.assertEqual(response.status_code, 200)
        self.assert_access_entry(captured, "audit_page", path)

    def test_in_app_navigation_logs_the_requested_page(self):
        path = "/audit/r/corp/activitymap"
        with self.assertLogs(logger, level="INFO") as captured:
            response = self.client.head(path)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"")
        self.assert_access_entry(captured, "audit_page", path)

    def test_successful_api_reads_include_json_and_plain_text(self):
        for path in ("/audit/api/account/0/skills", "/audit/api/extra/jb/export"):
            with self.subTest(path=path):
                with self.assertLogs(logger, level="INFO") as captured:
                    response = self.client.get(path, {"filter": "private-value"})
                self.assertEqual(response.status_code, 200)
                self.assert_access_entry(captured, "audit_api", path)

    def test_pending_applicant_read_records_the_reviewer(self):
        self.user1.user_permissions.add(Permission.objects.get_by_natural_key(
            "view_pending_group_applicants", "corptools", "characteraudit",
        ))
        group = Group.objects.create(name="Recruitment")
        group.authgroup.group_leaders.add(self.user1)
        GroupRequest.objects.create(group=group, user=self.user3)

        path = f"/audit/api/account/{self.char5.character_id}/skills"
        with self.assertLogs(logger, level="INFO") as captured:
            response = self.client.get(path)
        self.assertEqual(response.status_code, 200)
        self.assert_access_entry(captured, "audit_api", path)

    def test_fitting_skill_check_logs_the_path_without_the_input_fit(self):
        path = "/audit/api/extras/fitting2skills/0"
        with self.assertLogs(logger, level="INFO") as captured:
            response = self.client.post(path, "[Rifter, Private fitting label]", content_type="text/plain")
        self.assertEqual(response.status_code, 200)
        self.assert_access_entry(captured, "audit_api", path)

    def test_denied_reads_and_menu_requests_do_not_log_data_access(self):
        with self.assertNoLogs(logger, level="INFO"):
            response = self.client.get(f"/audit/api/account/{self.char3.character_id}/skills")
            self.assertEqual(response.status_code, 403)
            self.assertEqual(self.client.get("/audit/api/account/menu").status_code, 200)

    def test_anonymous_page_requests_do_not_log_access(self):
        self.client.logout()
        with self.assertNoLogs(logger, level="INFO"):
            response = self.client.head("/audit/r/0/account/skills")
        self.assertEqual(response.status_code, 302)
