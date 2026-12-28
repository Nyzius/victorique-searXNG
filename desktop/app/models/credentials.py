"""Use the system vault. API keys never fall back to plaintext on disk."""
from base64 import b64decode, b64encode
from contextlib import contextmanager
import os
import uuid


@contextmanager
def collection():
    import secretstorage
    with secretstorage.dbus_init() as connection:
        vault = secretstorage.get_default_collection(connection)
        if vault.is_locked() and vault.unlock():
            raise OSError("Desbloqueie o cofre de senhas do KDE.")
        yield vault


def attributes(identifier, endpoint):
    return {"application": "Victorique", "endpoint": endpoint, "id": identifier}


def protect(secret, endpoint):
    try:
        if os.name == "nt":
            import win32crypt
            protected = win32crypt.CryptProtectData(secret.encode(), "Victorique API", None, None, None, 1)
            return b64encode(protected).decode("ascii")
        identifier = uuid.uuid4().hex
        with collection() as vault:
            vault.create_item("Victorique API", attributes(identifier, endpoint), secret.encode())
        return "vault:" + identifier
    except Exception as exc:
        raise OSError("Não foi possível guardar a chave no cofre do sistema.") from exc


def retrieve(key, endpoint):
    try:
        if os.name == "nt":
            import win32crypt
            return win32crypt.CryptUnprotectData(b64decode(key), None, None, None, 1)[1].decode()
        if key.startswith("vault:"):
            with collection() as vault:
                return next(iter(vault.search_items(attributes(key[6:], endpoint)))).get_secret().decode()
    except Exception as exc:
        raise RuntimeError("Confira o cofre de senhas e a chave do provedor.") from exc
    raise RuntimeError("Salve a chave novamente neste sistema.")


def discard(key, endpoint):
    if not key or not key.startswith("vault:"):
        return
    with collection() as vault:
        for item in vault.search_items(attributes(key[6:], endpoint)):
            item.delete()
