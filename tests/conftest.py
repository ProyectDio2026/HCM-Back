import os

# Clave solo para las pruebas: la app no trae clave de cifrado por defecto.
os.environ.setdefault("HCM_DATA_KEY", "test-data-key")
