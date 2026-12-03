from rest_framework.permissions import BasePermission

ADMIN = "admin"
EDITOR = "editor"
VIEWER = "viewer"
ROLE_CHOICES = (ADMIN, EDITOR, VIEWER)


def get_effective_role(user):
    if not user.is_authenticated or not user.is_active:
        return None
    if user.is_superuser:
        return ADMIN

    prefetched_groups = getattr(user, "_prefetched_objects_cache", {}).get("groups")
    if prefetched_groups is None:
        roles = set(user.groups.filter(name__in=ROLE_CHOICES).values_list("name", flat=True))
    else:
        roles = {group.name for group in prefetched_groups if group.name in ROLE_CHOICES}
    return roles.pop() if len(roles) == 1 else None


def is_admin(user):
    return bool(
        user.is_authenticated
        and user.is_active
        and (user.is_superuser or get_effective_role(user) == ADMIN)
    )


class IsDMSAdmin(BasePermission):
    message = "Administrator access is required."

    def has_permission(self, request, view):
        return is_admin(request.user)
