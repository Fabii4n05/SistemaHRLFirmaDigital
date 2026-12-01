"""Punto de entrada de HRL Digital (local y Vercel).

Local:   python app.py   y abrir  http://127.0.0.1:5000
Vercel:  detecta automáticamente la variable `app` de este archivo.
"""
from hrl import crear_app

app = crear_app()

if __name__ == "__main__":
    print("\n  HRL Digital – Historia clínica con firma digital (DNIe)")
    print("  Abra en su navegador:  http://127.0.0.1:5000\n")
    app.run(host="127.0.0.1", port=5000, debug=False)
