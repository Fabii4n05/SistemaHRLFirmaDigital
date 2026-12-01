"""SOLO PARA PRUEBAS: firma un PDF con un certificado de prueba, sin lector ni DNIe.

Sirve para desarrollar y ensayar el flujo cuando no se tiene el lector a la mano.
El certificado lo crea este mismo script: NO lo emite RENIEC y NO tiene validez legal.
En la demostración real se firma con Firma Perú y el DNIe.

Uso:
  python herramientas/simular_firma.py firmar ATE-000001.pdf --dni <DNI del médico>
  python herramientas/simular_firma.py alterar ATE-000001_firmado_prueba.pdf
"""
import argparse
import datetime
import io
import os
import sys

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
from pyhanko.sign import signers

CARPETA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "certificados_prueba")


def certificado_prueba(dni, nombre):
    """Crea (o reutiliza) un certificado autofirmado con el DNI en el campo serialNumber, como en el DNIe."""
    os.makedirs(CARPETA, exist_ok=True)
    cert_path, key_path = os.path.join(CARPETA, f"{dni}.pem"), os.path.join(CARPETA, f"{dni}.key")
    if not os.path.exists(cert_path):
        clave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        sujeto = x509.Name([
            x509.NameAttribute(NameOID.COUNTRY_NAME, "PE"),
            x509.NameAttribute(NameOID.SERIAL_NUMBER, f"PNOPE-{dni}"),
            x509.NameAttribute(NameOID.COMMON_NAME, f"{nombre} (CERTIFICADO DE PRUEBA)"),
        ])
        ahora = datetime.datetime.now(datetime.timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(sujeto).issuer_name(sujeto).public_key(clave.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(ahora - datetime.timedelta(days=1))
                .not_valid_after(ahora + datetime.timedelta(days=730))
                .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=True, key_encipherment=False,
                                             data_encipherment=False, key_agreement=False, key_cert_sign=False,
                                             crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
                .sign(clave, hashes.SHA256()))
        with open(cert_path, "wb") as f:
            f.write(cert.public_bytes(serialization.Encoding.PEM))
        with open(key_path, "wb") as f:
            f.write(clave.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return cert_path, key_path


def firmar_bytes(datos_pdf: bytes, dni: str, nombre="PRUEBA FIRMANTE") -> bytes:
    cert_path, key_path = certificado_prueba(dni, nombre)
    firmante = signers.SimpleSigner.load(key_path, cert_path)
    salida = io.BytesIO()
    escritor = IncrementalPdfFileWriter(io.BytesIO(datos_pdf))
    signers.sign_pdf(escritor, signers.PdfSignatureMetadata(field_name="FirmaMedico", reason="Firma de prueba"),
                     signer=firmante, output=salida)
    return salida.getvalue()


def alterar_bytes(datos: bytes) -> bytes:
    """Cambia un byte del contenido firmado para demostrar que el sistema detecta la alteración."""
    datos = bytearray(datos)
    i = len(datos) // 3
    datos[i] = (datos[i] + 1) % 256
    return bytes(datos)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="accion", required=True)
    pf = sub.add_parser("firmar", help="Firma un PDF con un certificado de prueba")
    pf.add_argument("pdf")
    pf.add_argument("--dni", required=True, help="DNI que irá en el certificado de prueba")
    pf.add_argument("--nombre", default="PRUEBA FIRMANTE")
    pa = sub.add_parser("alterar", help="Crea una copia alterada de un PDF firmado")
    pa.add_argument("pdf")
    a = p.parse_args()
    with open(a.pdf, "rb") as f:
        datos = f.read()
    base, _ = os.path.splitext(a.pdf)
    if a.accion == "firmar":
        destino = f"{base}_firmado_prueba.pdf"
        with open(destino, "wb") as f:
            f.write(firmar_bytes(datos, a.dni, a.nombre))
        print(f"PDF firmado (certificado de PRUEBA, DNI {a.dni}): {destino}")
    else:
        destino = f"{base}_ALTERADO.pdf"
        with open(destino, "wb") as f:
            f.write(alterar_bytes(datos))
        print(f"Copia alterada: {destino}  (al subirla, el sistema debe rechazarla)")


if __name__ == "__main__":
    sys.exit(main())
