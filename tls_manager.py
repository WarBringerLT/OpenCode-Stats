"""Select or generate the server's private TLS credentials."""
import datetime
import ipaddress
import os
from pathlib import Path
import sys
import tempfile

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from scripts.create_tls import create_tls
from site_access import interface_addresses


def desired_addresses(host):
    """SAN IPs a bind needs: loopback always, plus the bind IP or, for the
    wildcard, every currently assigned interface address."""
    desired = {"127.0.0.1", "::1"}
    if host == "0.0.0.0":
        desired.update(item["host"] for item in interface_addresses()
                       if item["host"] not in {"127.0.0.1", "0.0.0.0"})
    else:
        desired.add(host)
    return desired


def covered_addresses(cert_path):
    """SAN IP addresses in a certificate; None when it is missing or unparseable."""
    try:
        leaf = x509.load_pem_x509_certificate(Path(cert_path).read_bytes())
    except (OSError, ValueError):
        return None
    try:
        return {str(ip) for ip in leaf.extensions.get_extension_for_class(
            x509.SubjectAlternativeName).value.get_values_for_type(x509.IPAddress)}
    except x509.ExtensionNotFound:
        return set()


def warn_custom_cert_coverage(certfile, host):
    """Advisory check for supplied certificates; never rewrites them."""
    covered = covered_addresses(certfile)
    if covered is None:
        return  # Hypercorn reports unreadable credentials itself.
    missing = sorted(desired_addresses(host) - covered)
    if missing:
        print(f"Warning: the configured TLS certificate does not cover {', '.join(missing)}. "
              "Browsers will warn on those addresses. Generate the certificate for every "
              "address clients use, or remove OPENCODE_STATS_TLS_CERT/OPENCODE_STATS_TLS_KEY "
              "and let Site access manage .tls/ credentials automatically.", file=sys.stderr)


def ensure_leaf_addresses(directory, host, additional_hosts=()):
    """Reissue only the generated server cert if the new bind needs more SANs."""
    directory = Path(directory)
    cert_path = directory / "server.crt"
    leaf = x509.load_pem_x509_certificate(cert_path.read_bytes())
    desired = desired_addresses(host)
    for additional in additional_hosts:
        desired.update(desired_addresses(additional))
    try:
        current = {str(ip) for ip in leaf.extensions.get_extension_for_class(
            x509.SubjectAlternativeName).value.get_values_for_type(x509.IPAddress)}
    except x509.ExtensionNotFound:
        current = set()
    if desired <= current:
        return
    ca = x509.load_pem_x509_certificate((directory / "ca.crt").read_bytes())
    ca_key = serialization.load_pem_private_key((directory / "ca.key").read_bytes(), password=None)
    if not isinstance(ca_key, ec.EllipticCurvePrivateKey) or (
        ca_key.public_key().public_bytes(serialization.Encoding.DER,
                                         serialization.PublicFormat.SubjectPublicKeyInfo) !=
        ca.public_key().public_bytes(serialization.Encoding.DER,
                                     serialization.PublicFormat.SubjectPublicKeyInfo)
    ):
        raise ValueError("The local CA certificate and private key do not match.")
    leaf_key = serialization.load_pem_private_key((directory / "server.key").read_bytes(), password=None)
    if not isinstance(leaf_key, ec.EllipticCurvePrivateKey):
        raise ValueError("Invalid local server private key.")
    now = datetime.datetime.now(datetime.timezone.utc)
    updated = (x509.CertificateBuilder()
               .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)]))
               .issuer_name(ca.subject).public_key(leaf_key.public_key())
               .serial_number(x509.random_serial_number())
               .not_valid_before(now - datetime.timedelta(minutes=5))
               .not_valid_after(min(now + datetime.timedelta(days=825), ca.not_valid_after_utc))
               .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
               .add_extension(x509.SubjectAlternativeName(
                   [x509.IPAddress(ipaddress.ip_address(ip)) for ip in sorted(desired)] +
                   [x509.DNSName("localhost")]), critical=False)
               .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
               .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
                              critical=False)
               .sign(ca_key, hashes.SHA256()))
    # Replace only the public leaf certificate; keep CA and private keys intact.
    fd, staged = tempfile.mkstemp(prefix=".server-", suffix=".crt", dir=directory)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(updated.public_bytes(serialization.Encoding.PEM))
        os.chmod(staged, 0o600)
        os.replace(staged, cert_path)
    finally:
        if os.path.exists(staged):
            os.unlink(staged)


def server_credentials(directory, host, certfile=None, keyfile=None, *, additional_hosts=()):
    """Return certificate and key paths, creating a private CA on first launch."""
    if bool(certfile) != bool(keyfile):
        raise ValueError("Set both OPENCODE_STATS_TLS_CERT and OPENCODE_STATS_TLS_KEY.")
    if certfile:
        warn_custom_cert_coverage(certfile, host)
        for additional in additional_hosts:
            warn_custom_cert_coverage(certfile, additional)
        return str(certfile), str(keyfile)
    directory = Path(directory)
    if not directory.exists():
        create_tls(directory, host)
    cert, key, ca = (directory / name for name in ("server.crt", "server.key", "ca.crt"))
    if not all(path.is_file() for path in (cert, key, ca)):
        raise ValueError(f"Incomplete TLS credentials in {directory}; restore them or configure explicit TLS credentials.")
    ensure_leaf_addresses(directory, host, additional_hosts)
    return str(cert), str(key)
