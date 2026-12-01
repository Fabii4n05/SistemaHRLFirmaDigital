"""Asistente para configurar la API de consulta de DNI.

Uso:  python configurar_api_dni.py

Sin token el sistema no consulta DNI: solo trabaja con datos reales del padrón de RENIEC.
1. Elija el proveedor (APIsPERU por defecto) y entre a su cuenta.
2. Pegue el token. El asistente hace una consulta de prueba con el DNI que usted indique.
3. Guarda DNI_API_PROVEEDOR y DNI_API_TOKEN en el archivo .env.
"""
import os
import shutil
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
ENV = os.path.join(BASE, ".env")
EJEMPLO = os.path.join(BASE, ".env.example")

OPCIONES = [
    ("apisperu", "APIsPERU", "https://apisperu.com", "API Consultas DNI/RUC (recomendado)"),
    ("jsonpe", "json.pe", "https://app.json.pe", "100 consultas gratis cada 30 días, sin tarjeta"),
    ("apiperu", "ApiPeruDev", "https://apiperu.dev", "plan gratuito"),
    ("decolecta", "Decolecta", "https://decolecta.com", "plan gratuito"),
    ("factiliza", "Factiliza", "https://factiliza.com", "según su plan; trae fecha de nacimiento y sexo"),
]


def guardar(valores):
    if not os.path.exists(ENV):
        shutil.copy(EJEMPLO, ENV)
    with open(ENV, encoding="utf-8") as f:
        lineas = f.read().splitlines()
    pendientes = dict(valores)
    for i, linea in enumerate(lineas):
        clave = linea.lstrip("# ").split("=", 1)[0].strip()
        if clave in pendientes:
            lineas[i] = f"{clave}={pendientes.pop(clave)}"
    lineas += [f"{k}={v}" for k, v in pendientes.items()]
    with open(ENV, "w", encoding="utf-8") as f:
        f.write("\n".join(lineas) + "\n")


def main():
    print("\n=== Configurar la API de consulta de DNI ===\n")
    for i, (_, nombre, web, plan) in enumerate(OPCIONES, 1):
        print(f"  {i}) {nombre:<11} {plan:<46} registro: {web}")
    eleccion = input("\nElija el proveedor [1]: ").strip() or "1"
    if eleccion not in [str(i) for i in range(1, len(OPCIONES) + 1)]:
        print("Opción no válida. No se guardó nada.")
        return 1
    clave, nombre, web, _ = OPCIONES[int(eleccion) - 1]
    if clave == "apisperu":
        print(f"\nEntre a su cuenta en {web} → panel → «API Consultas DNI/RUC», copie el token y péguelo aquí.")
    else:
        print(f"\nRegístrese en {web}, copie su token (API token) y péguelo aquí.")
    token = input("Token: ").strip()
    if not token:
        print("No se ingresó token. No se guardó nada (la consulta de DNI seguirá sin configurar).")
        return 1

    dni = input("DNI para una consulta de prueba (Enter para omitir): ").strip()
    if dni:
        os.environ["DNI_API_PROVEEDOR"], os.environ["DNI_API_TOKEN"] = clave, token
        sys.path.insert(0, BASE)
        from hrl import crear_app
        from hrl.reniec import consultar_dni
        app = crear_app()
        with app.app_context():
            r = consultar_dni(dni)
        if r["ok"]:
            extra = "".join(f" · {k}: {r[k]}" for k in ("fecha_nacimiento", "sexo") if r.get(k))
            print(f"\n  ✔ {r['nombre_completo']}{extra}  —  {r['mensaje']}")
        else:
            print(f"\n  ✘ {r['mensaje']}")
            if input("¿Guardar el token de todos modos? (s/N): ").strip().lower() != "s":
                print("No se guardó nada.")
                return 1

    guardar({"DNI_API_PROVEEDOR": clave, "DNI_API_TOKEN": token})
    print(f"\nListo: se guardó {nombre} en el archivo .env.")
    print("Reinicie el sistema (python app.py o INICIAR.bat).")
    print("En Vercel agregue las variables DNI_API_PROVEEDOR y DNI_API_TOKEN y pulse Redeploy.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
