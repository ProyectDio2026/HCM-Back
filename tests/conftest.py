import os

# Clave solo para las pruebas: la app no trae clave de cifrado por defecto.
os.environ.setdefault("HCM_DATA_KEY", "test-data-key")
os.environ.setdefault("HCM_SSO_SECRET", "test-sso-secret")
os.environ.setdefault("HCM_SESSION_SECRET", "test-session-secret")
