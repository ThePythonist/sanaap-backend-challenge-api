from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import IntegrityError, transaction
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from users.permissions import ROLE_CHOICES

User = get_user_model()


@transaction.atomic
def create_user(*, username, password, role, first_name="", last_name="", email=""):
    if role not in ROLE_CHOICES:
        raise ValidationError({"role": "Select a valid role."})
    normalized_username = User.normalize_username(username)
    try:
        with transaction.atomic():
            user = User.objects.create_user(
                username=normalized_username,
                password=password,
                first_name=first_name,
                last_name=last_name,
                email=email,
            )
    except IntegrityError as exc:
        if User.objects.filter(username=normalized_username).exists():
            raise ValidationError({"username": "A user with this username already exists."}) from exc
        raise
    group, _ = Group.objects.get_or_create(name=role)
    user.groups.add(group)
    return user


@transaction.atomic
def assign_user_role(*, actor, user_id, role):
    if role not in ROLE_CHOICES:
        raise ValidationError({"role": "Select a valid role."})
    if actor.pk == user_id:
        raise PermissionDenied("You cannot change your own role.")
    try:
        target = User.objects.select_for_update().get(pk=user_id)
    except User.DoesNotExist as exc:
        raise NotFound("User not found.") from exc
    if target.is_superuser:
        raise PermissionDenied("A superuser's role cannot be changed.")

    role_groups = Group.objects.filter(name__in=ROLE_CHOICES)
    target.groups.remove(*role_groups)
    group, _ = Group.objects.get_or_create(name=role)
    target.groups.add(group)
    return target
