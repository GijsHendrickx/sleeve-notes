from datetime import timedelta
from unittest.mock import patch

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from django_q.models import Task

from core.models import UserJobLock
from discogs_provider.models import DiscogsConnection
from feedback.models import Feedback
from print_runs.models import PrintRun
from records.models import BpmCache, Override, Release, Track


User = get_user_model()


class DeleteAccountTests(TestCase):
    def setUp(self):
        self.user, self.other = (self.make_user(n) for n in ("leaver", "stayer"))
        self.client.force_login(self.user)

    def make_user(self, name):
        user = User.objects.create_user(name)
        release = Release.objects.create(user=user, discogs_release_id=1, title="T")
        Track.objects.create(release=release, title="T")
        BpmCache.objects.create(user=user, cache_key="k", artist="A", title="T")
        Override.objects.create(user=user, release=release)
        PrintRun.objects.create(user=user, settings={}, release_ids=[1])
        Feedback.objects.create(user=user, message="m", environment="local")
        DiscogsConnection.objects.create(user=user, token="t", token_secret="s")
        now = timezone.now()
        Task.objects.create(
            id=f"task-{user.pk}", name=f"discogs_sync:{user.pk}", func="f",
            started=now, stopped=now, success=True,
        )
        return user

    def rows(self, user):
        """Rows per model that points at a user, found through the models, so
        a new one is included without anyone thinking of it."""
        return {
            f"{model.__name__}.{field.name}": model.objects.filter(**{field.name: user.pk}).count()
            for model in apps.get_models()
            for field in model._meta.concrete_fields
            if field.is_relation and field.related_model is User
        }

    def test_deletes_everything_of_this_user_only(self):
        gone, before = self.user.pk, self.rows(self.other)
        resp = self.client.post(reverse("users:delete"))
        self.assertRedirects(resp, reverse("landing"))
        self.assertFalse(User.objects.filter(pk=gone).exists())
        self.assertEqual(set(self.rows(self.user).values()), {0})
        self.assertEqual(self.rows(self.other), before)
        self.assertEqual(Track.objects.count(), 1)
        self.assertEqual(
            list(Task.objects.values_list("name", flat=True)), [f"discogs_sync:{self.other.pk}"]
        )
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_refuses_while_a_job_runs(self):
        UserJobLock.acquire(self.user, kind="discogs_sync")
        resp = self.client.post(reverse("users:delete"))
        self.assertContains(resp, "still running", status_code=409)
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())

    def test_a_dead_job_does_not_block(self):
        lock = UserJobLock.acquire(self.user, kind="discogs_sync")
        UserJobLock.objects.filter(pk=lock.pk).update(
            started_at=timezone.now() - timedelta(hours=1)
        )
        self.client.post(reverse("users:delete"))
        self.assertFalse(User.objects.filter(pk=self.user.pk).exists())

    def test_get_deletes_nothing(self):
        self.assertEqual(self.client.get(reverse("users:delete")).status_code, 405)
        self.assertContains(self.client.get(reverse("users:account")), "Delete my account")
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())

    def test_needs_a_login(self):
        self.client.logout()
        for method, name in ((self.client.get, "users:account"), (self.client.post, "users:delete")):
            self.assertEqual(method(reverse(name)).status_code, 302)
        self.assertEqual(User.objects.count(), 2)


class DiscogsOnlyTests(TestCase):
    def test_no_way_in_without_discogs(self):
        for path in ("signup/", "password/reset/", "password/change/", "email/"):
            self.assertEqual(self.client.post(f"/accounts/{path}").status_code, 404, path)
        User.objects.create_user("local", password="correct-horse-battery")
        self.client.post(
            "/accounts/login/", {"login": "local", "password": "correct-horse-battery"}
        )
        self.assertNotIn("_auth_user_id", self.client.session)


class UploadLimitTests(TestCase):
    def test_a_huge_csv_is_refused_before_it_is_stored(self):
        self.client.force_login(User.objects.create_user("uploader"))
        with patch("records.action_views.MAX_CSV_BYTES", 10), patch(
            "records.action_views.enqueue_discogs_sync"
        ) as enqueue:
            resp = self.client.post(
                reverse("records:action_discogs_import"),
                {"csv": SimpleUploadedFile("c.csv", b"x" * 11)},
            )
        self.assertContains(resp, "too big", status_code=400)
        enqueue.assert_not_called()
