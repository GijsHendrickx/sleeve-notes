from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from django_q.models import Task

from core.models import UserJobLock


class JobRunning(Exception):
    """A worker is still writing rows for this user."""


def delete_account(user_id: int) -> None:
    """Delete the user and, through the cascades, everything they own.

    Refuses while a job runs: its worker keeps the user's data in memory. A
    lock older than the worker's hard kill belongs to a job that died, and
    must not keep someone from leaving.
    """
    alive_since = timezone.now() - timedelta(seconds=settings.Q_CLUSTER["timeout"])
    with transaction.atomic():
        user = get_user_model().objects.select_for_update().get(pk=user_id)
        if UserJobLock.objects.filter(
            user=user, state=UserJobLock.STATE_RUNNING, started_at__gte=alive_since,
        ).exists():
            raise JobRunning
        # Finished jobs keep their arguments and release ids, without a
        # foreign key to the user, so no cascade reaches them.
        Task.objects.filter(
            name__in=[f"discogs_sync:{user_id}", f"bpm_cascade:{user_id}"]
        ).delete()
        user.delete()
