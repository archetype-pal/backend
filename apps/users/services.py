from django.db import transaction
from rest_framework.authtoken.models import Token


@transaction.atomic
def change_user_password(user, new_password: str) -> str:
    user.set_password(new_password)
    user.save(update_fields=["password"])
    Token.objects.filter(user=user).delete()
    return str(Token.objects.create(user=user).key)
