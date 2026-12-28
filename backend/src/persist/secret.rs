use aes_gcm::aead::{Aead, AeadCore, KeyInit, OsRng, Payload};
use aes_gcm::{Aes256Gcm, Nonce};

#[derive(Clone)]
pub struct SecretBox(Aes256Gcm);

impl SecretBox {
    pub fn from_hex(key: &str) -> anyhow::Result<Self> {
        let bytes = hex::decode(key.trim()).map_err(|_| anyhow::anyhow!("LOOM_SECRET_KEY must be 64 hex characters"))?;
        Aes256Gcm::new_from_slice(&bytes)
            .map(Self)
            .map_err(|_| anyhow::anyhow!("LOOM_SECRET_KEY must be 64 hex characters"))
    }

    pub fn seal(&self, aad: &str, plain: &str) -> anyhow::Result<Vec<u8>> {
        let nonce = Aes256Gcm::generate_nonce(&mut OsRng);
        let sealed = self
            .0
            .encrypt(&nonce, Payload { msg: plain.as_bytes(), aad: aad.as_bytes() })
            .map_err(|_| anyhow::anyhow!("failed to encrypt store secret"))?;
        Ok([nonce.as_slice(), &sealed].concat())
    }

    pub fn open(&self, aad: &str, sealed: &[u8]) -> anyhow::Result<String> {
        anyhow::ensure!(sealed.len() > 12, "invalid store secret");
        let (nonce, body) = sealed.split_at(12);
        let plain = self
            .0
            .decrypt(Nonce::from_slice(nonce), Payload { msg: body, aad: aad.as_bytes() })
            .map_err(|_| anyhow::anyhow!("failed to decrypt store secret"))?;
        Ok(String::from_utf8(plain)?)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn roundtrip_is_bound_to_aad() {
        let sb = SecretBox::from_hex(&"01".repeat(32)).unwrap();
        let sealed = sb.seal("t/s", "pw").unwrap();
        assert_eq!(sb.open("t/s", &sealed).unwrap(), "pw");
        assert!(sb.open("t/other", &sealed).is_err());
        assert!(SecretBox::from_hex("short").is_err());
    }
}
