# User roles and administration

The `users` API manages ordinary Django accounts and their DMS role. It reuses
Django's built-in `User` and `Group` models. The roles `admin`, `editor`, and
`viewer` are seeded by a data migration. A role is resolved from current group
membership on every HTTP request, so role changes apply to existing access JWTs
without refreshing the token.

| Capability | Admin | Editor | Viewer |
| --- | --- | --- | --- |
| Create accounts, list/retrieve accounts, assign roles | Yes | No | No |
| Retrieve own account | Yes | Yes | Yes |
| Read documents | Future document API | Future document API | Future document API |
| Upload/update documents | Future document API | Future document API | No |
| Delete documents | Future document API | No | No |
| Receive authenticated WebSocket notifications | Yes | Yes | Yes |

Active Django superusers have effective application-admin access even without a
group. `is_staff` alone is not application admin. An admin role does not grant
Django staff or superuser status. Ordinary accounts without exactly one DMS role
have no DMS role; conflicting memberships fail closed. Changing a role replaces
only DMS group membership and retains unrelated groups. Administrators cannot
change their own role or change a superuser's role.

## Endpoints

All endpoints use the existing JWT authentication.

- `POST /api/v1/users/` creates an account. Required fields: `username`,
  `password`, and `role`. Optional fields: `first_name`, `last_name`, and `email`.
  Passwords are checked against Django's configured validators. The response
  contains safe account fields and never contains a password.
- `GET /api/v1/users/` returns an ID-ordered, paginated account list. The existing
  pagination envelope is used (10 by default, up to 50 per page).
- `GET /api/v1/users/?user_id=12` retrieves one account.
- `PUT /api/v1/users/role/?user_id=12` accepts `{"role":"viewer"}` to replace
  that account's DMS role.
- `GET /api/v1/users/me/` returns the authenticated user's safe account fields
  and effective role. A user with no single DMS role receives `"role": null`.

The first four operations require an application admin or active superuser. The
current-user endpoint is available to any active authenticated account, including
accounts without a role or a `Profile` row. Invalid inputs return DRF validation
errors; insufficient privileges return 403; missing accounts return 404.

## Bootstrap

The existing superuser is the bootstrap administrator; no role backfill is needed.
If the environment has no superuser, create one through the existing Django
management command, then obtain a JWT from `POST /api/v1/auth/login/`:

```sh
docker compose exec web python manage.py createsuperuser
```

Use that JWT to create ordinary admins, editors, and viewers. An application
admin account does not need `is_staff` and cannot access Django admin unless it
has separately been granted Django staff status outside these API endpoints.

Document endpoints and enforcement of document-specific permissions are deferred
to the document application stage. WebSocket access remains based on the existing
active-user JWT flow and does not require a DMS role.
