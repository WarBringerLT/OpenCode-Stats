"""Create a private CA and server certificate. Never overwrite existing keys."""
import argparse
import csv
import datetime
import ipaddress
import os
from pathlib import Path
import secrets
import subprocess

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


def create_tls(directory, address):
    """Create new CA and leaf files in a new directory, refusing replacement."""
    ip = ipaddress.ip_address(address)
    directory = Path(directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    if os.name == "nt":
        # chmod/mode does not restrict inherited Windows ACLs. Protect the
        # directory before writing any private key, and fail closed on error.
        output = subprocess.check_output(["whoami", "/user", "/fo", "csv", "/nh"], text=True)
        sid = next(csv.reader(output.splitlines()))[1]
        subprocess.run(["icacls", str(directory), "/inheritancelevel:r", "/grant:r",
                        f"*{sid}:(OI)(CI)F", "*S-1-5-18:(OI)(CI)F"],
                       check=True, capture_output=True)
    now = datetime.datetime.now(datetime.timezone.utc)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    leaf_key = ec.generate_private_key(ec.SECP256R1())
    # The label helps distinguish independently generated installations when
    # the owner reviews trusted roots on a device. Keys and serials are random too.
    ca_name = x509.Name([x509.NameAttribute(
        NameOID.COMMON_NAME, f"OpenCode Stats local CA ({secrets.token_hex(8)})")])
    leaf_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, str(ip))])
    ca = (x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name)
          .public_key(ca_key.public_key()).serial_number(x509.random_serial_number())
          .not_valid_before(now - datetime.timedelta(minutes=5))
          .not_valid_after(now + datetime.timedelta(days=3650))
          .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .add_extension(x509.KeyUsage(True, False, False, False, False, True, True, False, False),
                         critical=True)
          .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
          .sign(ca_key, hashes.SHA256()))
    leaf = (x509.CertificateBuilder().subject_name(leaf_name).issuer_name(ca.subject)
            .public_key(leaf_key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(now + datetime.timedelta(days=825))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.SubjectAlternativeName([
                x509.IPAddress(ip), x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
                x509.IPAddress(ipaddress.ip_address("::1")), x509.DNSName("localhost"),
            ]), critical=False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .sign(ca_key, hashes.SHA256()))
    def write(name, data):
        fd = os.open(directory / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as out:
            out.write(data)
    def key_bytes(key):
        return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                 serialization.NoEncryption())
    write("ca.key", key_bytes(ca_key))
    write("ca.crt", ca.public_bytes(serialization.Encoding.PEM))
    write("server.key", key_bytes(leaf_key))
    write("server.crt", leaf.public_bytes(serialization.Encoding.PEM))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ip", required=True, help="IP address clients use to reach this host")
    parser.add_argument("--dir", default=".tls", help="new directory for certificates and private keys")
    args = parser.parse_args()
    create_tls(args.dir, args.ip)
    print(f"Created certificates in {args.dir}; install only ca.crt on client devices.")
