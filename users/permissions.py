from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db.models.signals import m2m_changed
from django.dispatch import receiver
from rest_framework.permissions import BasePermission

from common.customlogs import make_log

ADMIN = "admin"
EDITOR = "editor"
VIEWER = "viewer"
ROLE_CHOICES = (ADMIN, EDITOR, VIEWER)
ROLE_CACHE_TIMEOUT = 3600

User = get_user_model()


def role_cache_key(user_id):
    return f"user:role:{user_id}"


def single_role(names):
    roles = set(names)
    return roles.pop() if len(roles) == 1 else None


def cached_role(user):
    key = role_cache_key(user.pk)
    try:
        role = cache.get(key)
        if role is None:
            role = single_role(user.groups.filter(name__in=ROLE_CHOICES).values_list("name", flat=True))
            cache.set(key, role or "", timeout=ROLE_CACHE_TIMEOUT)
        return role or None
    except Exception as e:
        make_log("error", f"Role cache unavailable for user {user.pk}: {e}", exc_info=True)
        return single_role(user.groups.filter(name__in=ROLE_CHOICES).values_list("name", flat=True))


def get_effective_role(user):
    if not user.is_authenticated or not user.is_active:
        return None
    if user.is_superuser:
        return ADMIN
    prefetched_groups = getattr(user, "_prefetched_objects_cache", {}).get("groups")
    if prefetched_groups is not None:
        return single_role(group.name for group in prefetched_groups if group.name in ROLE_CHOICES)
    return cached_role(user)


class HasRole(BasePermission):
    message = "Your role does not allow this action."

    def has_permission(self, request, view):
        allowed = view.required_roles.get(request.method)
        return allowed is None or get_effective_role(request.user) in allowed


@receiver(m2m_changed, sender=User.groups.through)
def clear_role_cache(sender, instance, action, reverse, pk_set, **kwargs):
    if action not in ("post_add", "post_remove", "post_clear"):
        return
    user_ids = list(pk_set or ()) if reverse else [instance.pk]
    try:
        cache.delete_many([role_cache_key(user_id) for user_id in user_ids])
    except Exception as e:
        make_log("error", f"Role cache invalidation failed for users {user_ids}: {e}", exc_info=True)
