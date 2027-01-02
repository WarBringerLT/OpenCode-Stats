# Private HTTPS & device trust

[← Overview](../README.md) · [Install](../INSTALL.md) · [Android](android.md) · [iPhone & iPad](ios.md)

## The short version

The dashboard uses HTTPS by default. On first launch it creates its own small,
private certificate authority (CA) in `.tls/`. Think of the CA as a seal your
devices must recognise before they can verify *this* dashboard. Trust **only the
public `.tls/ca.crt`** on devices you control; never share `.tls/ca.key` or
`server.key`. A browser's “continue anyway” button is not a substitute.

On the host computer, open **https://localhost:8787**. Another device cannot
use `localhost` to reach that computer: it needs the host's private LAN/VPN
address, and the server must be configured to listen there.

## Allow another device

1. Set up the owner locally first. In **Configuration → Site access**, select
   the active private IPv4 interface and HTTPS port; save, then confirm the
   separate restart prompt. One interface is narrower than `0.0.0.0` (all
   interfaces). Keep firewall access limited to devices you intend to use.
2. On the new device, open `https://<your-server-private-IP>:<your-port>`.
   Use the **actual address you selected**, not an example or `localhost`.
   A certificate must cover the exact address in the URL. If your address
   changes, restart the app so generated server credentials can be refreshed.
3. Use **Set up trusted HTTPS on this device** on the sign-in page (or download
   the public CA from Site access). Before installing it, compare its SHA-256
   fingerprint against the certificate **on the host**, through a separate
   trusted channel. A fingerprint shown on a warning-bypassed web page does
   not verify itself. Then follow the [Android](android.md) or
   [iPhone/iPad](ios.md) guide.
4. Reopen the exact HTTPS address without bypassing a browser warning. A new
   address/port is a new browser origin, so you may need to sign in again.

The certificate-download button appears only after owner setup and when the
active server certificate has a matching public CA available. With a custom,
publicly trusted certificate there may be no local CA to install.

## If it won't connect

| Symptom | Check |
| --- | --- |
| Connection refused | App running? Correct private address and port? Site access bind and firewall? |
| Certificate name mismatch | Does the URL use the same address covered by the certificate? Restart after changing interfaces. |
| “Not trusted” warning | Did you install **the public CA**, verify its fingerprint independently, and enable full trust on iOS? |
| The site opens but login fails | Do not bypass a certificate warning. Restore proper trust, then reopen the HTTPS URL. |

If the chosen interface disappears, temporarily set **both**
`OPENCODE_STATS_HOST=127.0.0.1` and `OPENCODE_STATS_PORT=8787` in the server
environment, restart, and correct Site access locally. These overrides take
precedence over the saved setting and lock the Site access editor until removed.
If you bring your own TLS certificate, the app does not reissue it; ensure
every address you use is already covered.

## Keep the trust boundary small

- The default loopback bind is safest. An all-interface bind can expose the
  dashboard more widely if routes, firewall or port forwarding permit it.
  Don't publish it directly to the internet.
- Trusting a private CA gives it authority beyond this one site. Limit the
  devices that trust it, protect its private key, and remove trust if compromised.
- `.tls/` holds identity keys; `data/` holds local settings. Never commit or
  share either. Back up `data/stats.sqlite3` **together with**
  `data/secret.key`.
- Generated certificates are reissued when a new bind address needs coverage;
  renewal before expiration is not automatic. If an existing certificate
  expires, investigate and renew rather than bypassing warnings.

For the full threat model and configuration contract, see
[architecture · security boundary](architecture.md#security-boundary).
