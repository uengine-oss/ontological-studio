//! HTTPS for the connectors that talk HTTP (ClickHouse, Snowflake, BigQuery, Elasticsearch,
//! InfluxDB): rustls with the Mozilla roots built in, so the same binary works on Linux, macOS
//! and Windows. A source with a self-signed certificate (Elasticsearch 8 installs one) can turn
//! checking off with server option `tls_verify 'false'` — the traffic is still encrypted.

use crate::core::*;
use serde_json::Value;
use std::collections::HashMap;
use std::sync::Arc;
use std::time::Duration;

pub fn agent(o: &HashMap<String, String>) -> ureq::Agent {
    let read = o.get("read_timeout").and_then(|v| v.parse::<u64>().ok()).unwrap_or(300);
    let mut b = ureq::AgentBuilder::new()
        .timeout_connect(Duration::from_secs(15))
        .timeout_read(Duration::from_secs(read))
        .user_agent("ontological-studio-connectors/0.1");
    if o.get("tls_verify").map(|v| v == "false" || v == "off" || v == "0").unwrap_or(false) {
        b = b.tls_config(Arc::new(insecure_tls()));
    }
    b.build()
}

/// Whether server option `ssl` says TLS (None: not said).
pub fn ssl_option(o: &HashMap<String, String>) -> Option<bool> {
    match o.get("ssl").map(|s| s.to_ascii_lowercase()).as_deref() {
        Some("true" | "on" | "1" | "require" | "yes") => Some(true),
        Some("false" | "off" | "0" | "disable" | "no") => Some(false),
        _ => None,
    }
}

/// `http(s)://host[:port]` from `host` (a name, or already a URL) and `port`. TLS when server
/// option `ssl` says so, else when the port is one of the source's TLS ports (`tls_ports`) —
/// a port mapped elsewhere (Docker) needs `ssl` said.
pub fn base_url(o: &HashMap<String, String>, default_port: u16, tls_ports: &[u16]) -> R<String> {
    let port: u16 = o.get("port").and_then(|p| p.parse().ok()).unwrap_or(default_port);
    base_url_tls(o, default_port, ssl_option(o).unwrap_or(tls_ports.contains(&port)))
}

pub fn base_url_tls(o: &HashMap<String, String>, default_port: u16, tls: bool) -> R<String> {
    let host = need(o, "host")?.trim().trim_end_matches('/');
    if host.starts_with("http://") || host.starts_with("https://") {
        return Ok(host.to_string());
    }
    let port: u16 = o.get("port").and_then(|p| p.parse().ok()).unwrap_or(default_port);
    let scheme = if tls { "https" } else { "http" };
    let default = if tls { 443 } else { 80 };
    Ok(if port == default { format!("{scheme}://{host}") } else { format!("{scheme}://{host}:{port}") })
}

/// A JSON response, or the source's own message for an error status.
pub fn json(r: Result<ureq::Response, ureq::Error>, message: impl Fn(&Value) -> Option<String>) -> R<Value> {
    match r {
        Ok(resp) => resp.into_json::<Value>().map_err(|e| OgError::Http(e.to_string())),
        Err(e) => Err(error(e, message)),
    }
}

pub fn error(e: ureq::Error, message: impl Fn(&Value) -> Option<String>) -> OgError {
    match e {
        ureq::Error::Status(code, resp) => {
            let body = resp.into_string().unwrap_or_default();
            let msg = serde_json::from_str::<Value>(&body).ok().and_then(|v| message(&v)).unwrap_or(body);
            OgError::Remote(format!("HTTP {code}: {}", msg.trim()))
        }
        ureq::Error::Transport(t) => {
            // the URL without its query (settings, tokens)
            let url = t.url().map(|u| format!("{}://{}{} — ", u.scheme(), u.host_str().unwrap_or(""), u.port().map(|p| format!(":{p}")).unwrap_or_default()));
            OgError::Http(format!("{}{}", url.unwrap_or_default(), t.message().map(String::from).unwrap_or_else(|| t.kind().to_string())))
        }
    }
}

pub fn basic(user: &str, password: &str) -> String {
    use base64::Engine;
    format!("Basic {}", base64::engine::general_purpose::STANDARD.encode(format!("{user}:{password}")))
}

// ------------------------------------------------------------------------------------------- no checking
#[allow(deprecated)] // the ring provider: the one that builds the same everywhere (no aws-lc / cmake / nasm)
fn insecure_tls() -> rustls::ClientConfig {
    let provider = Arc::new(rustls::crypto::ring::default_provider());
    rustls::ClientConfig::builder_with_provider(provider.clone())
        .with_safe_default_protocol_versions()
        .expect("TLS versions")
        .dangerous()
        .with_custom_certificate_verifier(Arc::new(NoVerify(provider)))
        .with_no_client_auth()
}

#[derive(Debug)]
struct NoVerify(Arc<rustls::crypto::CryptoProvider>);

impl rustls::client::danger::ServerCertVerifier for NoVerify {
    fn verify_server_cert(
        &self,
        _end_entity: &rustls::pki_types::CertificateDer<'_>,
        _intermediates: &[rustls::pki_types::CertificateDer<'_>],
        _server_name: &rustls::pki_types::ServerName<'_>,
        _ocsp_response: &[u8],
        _now: rustls::pki_types::UnixTime,
    ) -> Result<rustls::client::danger::ServerCertVerified, rustls::Error> {
        Ok(rustls::client::danger::ServerCertVerified::assertion())
    }
    fn verify_tls12_signature(
        &self,
        message: &[u8],
        cert: &rustls::pki_types::CertificateDer<'_>,
        dss: &rustls::DigitallySignedStruct,
    ) -> Result<rustls::client::danger::HandshakeSignatureValid, rustls::Error> {
        rustls::crypto::verify_tls12_signature(message, cert, dss, &self.0.signature_verification_algorithms)
    }
    fn verify_tls13_signature(
        &self,
        message: &[u8],
        cert: &rustls::pki_types::CertificateDer<'_>,
        dss: &rustls::DigitallySignedStruct,
    ) -> Result<rustls::client::danger::HandshakeSignatureValid, rustls::Error> {
        rustls::crypto::verify_tls13_signature(message, cert, dss, &self.0.signature_verification_algorithms)
    }
    fn supported_verify_schemes(&self) -> Vec<rustls::SignatureScheme> {
        self.0.signature_verification_algorithms.supported_schemes()
    }
}

// ------------------------------------------------------------------------------------------- RS256 JWT
/// A signed RS256 JWT (Google service accounts, Snowflake key pairs) from a PKCS#8 PEM key.
pub fn jwt_rs256(header: &Value, claims: &Value, pem: &str) -> R<String> {
    use base64::Engine;
    let b64 = base64::engine::general_purpose::URL_SAFE_NO_PAD;
    let der = pem_der(pem)?;
    let key = ring::signature::RsaKeyPair::from_pkcs8(&der)
        .map_err(|e| opt_err(format!("private key is not an unencrypted PKCS#8 RSA key: {e}")))?;
    let input = format!("{}.{}", b64.encode(header.to_string()), b64.encode(claims.to_string()));
    let mut sig = vec![0; key.public().modulus_len()];
    key.sign(&ring::signature::RSA_PKCS1_SHA256, &ring::rand::SystemRandom::new(), input.as_bytes(), &mut sig)
        .map_err(|e| opt_err(format!("signing failed: {e}")))?;
    Ok(format!("{input}.{}", b64.encode(sig)))
}

pub fn pem_der(pem: &str) -> R<Vec<u8>> {
    use base64::Engine;
    let body: String = pem
        .replace("\\n", "\n")
        .lines()
        .filter(|l| !l.starts_with("-----"))
        .map(str::trim)
        .collect();
    base64::engine::general_purpose::STANDARD
        .decode(body)
        .map_err(|e| opt_err(format!("private key is not PEM: {e}")))
}

/// SHA-256 of the public key of a PKCS#8 RSA key, as Snowflake's key fingerprint `SHA256:<b64>`.
pub fn public_key_fingerprint(pem: &str) -> R<String> {
    use base64::Engine;
    let der = pem_der(pem)?;
    let key = ring::signature::RsaKeyPair::from_pkcs8(&der)
        .map_err(|e| opt_err(format!("private key is not an unencrypted PKCS#8 RSA key: {e}")))?;
    // ring gives the PKCS#1 RSAPublicKey; Snowflake fingerprints the SubjectPublicKeyInfo
    let pkcs1 = key.public().as_ref();
    let spki = spki_of_rsa(pkcs1);
    let digest = ring::digest::digest(&ring::digest::SHA256, &spki);
    Ok(format!("SHA256:{}", base64::engine::general_purpose::STANDARD.encode(digest.as_ref())))
}

fn der_len(n: usize) -> Vec<u8> {
    if n < 128 {
        vec![n as u8]
    } else {
        let bytes: Vec<u8> = n.to_be_bytes().iter().copied().skip_while(|b| *b == 0).collect();
        let mut v = vec![0x80 | bytes.len() as u8];
        v.extend(bytes);
        v
    }
}

fn spki_of_rsa(pkcs1: &[u8]) -> Vec<u8> {
    // AlgorithmIdentifier { rsaEncryption, NULL }
    let alg: &[u8] = &[0x30, 0x0d, 0x06, 0x09, 0x2a, 0x86, 0x48, 0x86, 0xf7, 0x0d, 0x01, 0x01, 0x01, 0x05, 0x00];
    let mut bitstring = vec![0x03];
    bitstring.extend(der_len(pkcs1.len() + 1));
    bitstring.push(0);
    bitstring.extend_from_slice(pkcs1);
    let mut out = vec![0x30];
    out.extend(der_len(alg.len() + bitstring.len()));
    out.extend_from_slice(alg);
    out.extend(bitstring);
    out
}

pub fn now_secs() -> u64 {
    std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0)
}
