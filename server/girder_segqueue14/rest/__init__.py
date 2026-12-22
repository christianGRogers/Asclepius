"""SegQueue14 REST resources, all under one ``/segqueue14`` prefix."""

from .activity import ActivityResource14
from .admin import AdminResource14
from .queue import QueueResource14
from .review import ReviewResource14

__all__ = ["ActivityResource14", "AdminResource14", "QueueResource14", "ReviewResource14"]
