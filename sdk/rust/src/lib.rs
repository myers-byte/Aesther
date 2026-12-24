//! Client for the AETHER control plane on this computer.
//!
//! It speaks plain HTTP and therefore accepts only loopback addresses. To reach another computer, use a tunnel.

use serde_json::{json, Value};
use std::io::{Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::time::{Duration, Instant};
use std::{fmt, io, thread};

#[derive(Debug)]
pub enum Error {
    /// The control plane refused or failed; the text says why.
    Refused { status: u16, message: String },
    Io(io::Error),
    /// The answer was not what an AETHER control plane sends.
    Malformed,
    TimedOut,
}

impl fmt::Display for Error {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Error::Refused { message, .. } => f.write_str(message),
            Error::Io(error) => error.fmt(f),
            Error::Malformed => f.write_str("unexpected answer"),
            Error::TimedOut => f.write_str("the job did not finish in time"),
        }
    }
}

impl std::error::Error for Error {}

impl From<io::Error> for Error {
    fn from(error: io::Error) -> Self {
        Error::Io(error)
    }
}

pub struct Client {
    address: SocketAddr,
    token: String,
}

impl Client {
    /// `address` is usually `127.0.0.1:8787`. Returns `None` for an address outside this computer, or a token
    /// that could not be sent safely.
    pub fn new(address: SocketAddr, token: &str) -> Option<Self> {
        let plain = token.bytes().all(|byte| byte.is_ascii_graphic());
        (address.ip().is_loopback() && plain).then(|| Client { address, token: token.into() })
    }

    pub fn request(&self, method: &str, path: &str, body: Option<&Value>) -> Result<Value, Error> {
        if !path.bytes().all(|byte| byte.is_ascii_graphic()) {
            return Err(Error::Malformed);
        }
        let body = body.map(Value::to_string).unwrap_or_default();
        let mut stream = TcpStream::connect_timeout(&self.address, Duration::from_secs(10))?;
        stream.set_read_timeout(Some(Duration::from_secs(600)))?;
        write!(
            stream,
            "{method} {path} HTTP/1.0\r\nHost: {}\r\nAuthorization: Bearer {}\r\n\
             Content-Type: application/json\r\nContent-Length: {}\r\n\r\n{body}",
            self.address,
            self.token,
            body.len()
        )?;
        let mut answer = String::new();
        stream.take(64 << 20).read_to_string(&mut answer)?;
        let (head, text) = answer.split_once("\r\n\r\n").ok_or(Error::Malformed)?;
        let status = head.split(' ').nth(1).and_then(|code| code.parse().ok()).ok_or(Error::Malformed)?;
        let value: Value = serde_json::from_str(text).map_err(|_| Error::Malformed)?;
        if status >= 300 {
            let message = value["error"].as_str().unwrap_or("refused").to_owned();
            return Err(Error::Refused { status, message });
        }
        Ok(value)
    }

    pub fn guests(&self) -> Result<Vec<Value>, Error> {
        let found = self.request("GET", "/api/vms", None)?;
        found["instances"].as_array().cloned().ok_or(Error::Malformed)
    }

    /// Run an action such as start, stop, checkpoint or rewind.
    pub fn guest(&self, id: &str, action: &str, options: &Value) -> Result<Value, Error> {
        self.request("POST", &format!("/api/vms/{id}/{action}"), Some(options))
    }

    /// Submit a job, wait for it and return its result.
    pub fn run_job(&self, kind: &str, payload: &Value, timeout: Duration) -> Result<Value, Error> {
        let job = self.request("POST", "/api/jobs", Some(&json!({"kind": kind, "payload": payload})))?;
        let path = format!("/api/jobs/{}", job["id"].as_str().ok_or(Error::Malformed)?);
        let limit = Instant::now() + timeout;
        while Instant::now() < limit {
            let mut job = self.request("GET", &path, None)?;
            match job["status"].as_str() {
                Some("completed") => return Ok(job["result"].take()),
                Some("failed" | "cancelled") => {
                    let message = job["error"].as_str().unwrap_or("the job did not finish").to_owned();
                    return Err(Error::Refused { status: 409, message });
                }
                _ => thread::sleep(Duration::from_millis(500)),
            }
        }
        Err(Error::TimedOut)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_this_computer_and_a_plain_token_are_accepted() {
        assert!(Client::new("192.168.1.2:8787".parse().unwrap(), "t").is_none());
        assert!(Client::new("127.0.0.1:8787".parse().unwrap(), "t\r\nX: y").is_none());
    }

    #[test]
    fn against_a_live_control_plane() {
        let Ok(url) = std::env::var("AETHER_URL") else { return };
        let address = url.trim_start_matches("http://").parse().unwrap();
        let token = std::env::var("AETHER_OPERATOR_TOKEN").unwrap();
        let client = Client::new(address, &token).unwrap();
        assert_eq!(client.guests().unwrap()[0]["id"], "default");
        let result = client.run_job("capacity_estimate", &json!({}), Duration::from_secs(30)).unwrap();
        assert!(result.is_object());
        let refused = Client::new(address, "wrong").unwrap().guest("default", "stop", &json!({}));
        assert!(matches!(refused, Err(Error::Refused { status: 401, .. })));
    }
}
