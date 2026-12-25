//! The network: one virtio card, the smoltcp TCP/IP stack, a small web server, and fetching for the shell.

use crate::drivers::{crash, load, store, Virtio, QUEUE, DMA};
use crate::*;
use alloc::string::ToString;
use alloc::vec;
use alloc::vec::Vec;
use alloc::format;
use smoltcp::iface::{Config, Interface, SocketHandle, SocketSet};
use smoltcp::phy::{Device, DeviceCapabilities, Medium, RxToken, TxToken};
use smoltcp::socket::{dhcpv4, dns, tcp};
use smoltcp::time::Instant;
use smoltcp::wire::{DnsQueryType, EthernetAddress, IpAddress, IpCidr};

const PAGE: usize = 4096;
const ROOM: usize = 1536;
const HEADER: usize = 12;
const RECEIVED: u16 = 16; // frames that may wait while this program is busy
const OUT: usize = 12 * PAGE;
const PORT: u16 = 80;

pub const STATUS: u64 = 1; // answered with address, gateway and what was moved
pub const TEXT: u64 = 2; // one piece of a URL, 16 bytes at most
pub const FETCH: u64 = 3; // fetch that URL; answered at once
pub const RESULT: u64 = 4; // how far it is: 0 busy, 1 done and stored, 2 failed

struct Card {
    device: Virtio,
    ready: Option<u16>, // a received frame that is being read
    moved: [u64; 2],
}

fn place(slot: u16) -> usize {
    2 * PAGE + slot as usize * ROOM
}

impl Card {
    fn give_back(&mut self) {
        if let Some(slot) = self.ready.take() {
            self.device.offer(0, slot, &[(place(slot), ROOM as u32, true)]);
        }
    }
}

struct Frame(Vec<u8>);
struct Out<'a>(&'a mut Card);

impl RxToken for Frame {
    fn consume<R, F: FnOnce(&[u8]) -> R>(self, read: F) -> R {
        read(&self.0)
    }
}
impl TxToken for Out<'_> {
    fn consume<R, F: FnOnce(&mut [u8]) -> R>(self, size: usize, fill: F) -> R {
        let whole = unsafe { core::slice::from_raw_parts_mut((DMA + OUT) as *mut u8, HEADER + size.max(60)) };
        whole.fill(0);
        let result = fill(&mut whole[HEADER..HEADER + size]);
        self.0.device.offer(1, 0, &[(OUT, whole.len() as u32, false)]);
        while self.0.device.done(1).is_none() {
            core::hint::spin_loop(); // the board takes a frame at once
        }
        self.0.moved[1] += size as u64;
        result
    }
}

impl Device for Card {
    type RxToken<'a> = Frame;
    type TxToken<'a> = Out<'a>;

    fn receive(&mut self, _: Instant) -> Option<(Frame, Out<'_>)> {
        let (slot, size) = self.device.done(0)?;
        let slot = slot % RECEIVED;
        let size = (size as usize).clamp(HEADER, ROOM) - HEADER;
        let from = unsafe { core::slice::from_raw_parts((DMA + place(slot) + HEADER) as *const u8, size) };
        let frame = Frame(from.to_vec());
        self.ready = Some(slot);
        self.give_back();
        self.moved[0] += size as u64;
        Some((frame, Out(self)))
    }
    fn transmit(&mut self, _: Instant) -> Option<Out<'_>> {
        Some(Out(self))
    }
    fn capabilities(&self) -> DeviceCapabilities {
        let mut able = DeviceCapabilities::default();
        able.max_transmission_unit = 1514;
        able.medium = Medium::Ethernet;
        able.max_burst_size = Some(1);
        able
    }
}

/// One visitor of the web server.
struct Visit {
    socket: SocketHandle,
    asked: Vec<u8>,
    answer: Vec<u8>,
    sent: usize,
}

struct Fetch {
    host: String,
    path: String,
    port: u16,
    name: String,
    query: Option<dns::QueryHandle>,
    got: Vec<u8>,
    asked: bool,
    until: u64,
    result: [u64; 4],
}

fn page() -> String {
    let mut rows = String::new();
    for (id, name) in NAMES.iter().enumerate() {
        let found = system(14, [7, id as u64, 0, 0, 0, 0]).words;
        let state = ["stopped", "running", "ready", "waiting", "busy"][(found[0] & 7) as usize];
        let row = format!(
            "<tr><td>{id}<td>{name}<td>{state}<td>{:.1} s<td>{} KiB<td>{}",
            found[1] as f32 / 1000.0,
            found[2] * 4,
            (found[0] >> 8).saturating_sub(1)
        );
        rows += &row;
    }
    let all = system(14, [7, u64::MAX, 0, 0, 0, 0]).words;
    let files = files::list().unwrap_or_default();
    let listed: String =
        files.iter().map(|(name, size, _)| format!("<li><a href=/files/{name}>{name}</a> {size} bytes")).collect();
    format!(
        "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'><title>AETHER microkernel</title>\
<style>body{{font:16px system-ui;max-width:46rem;margin:2rem auto;padding:0 1rem;background:#0d1017;color:#e8ecf4}}\
table{{width:100%;border-collapse:collapse}}td,th{{text-align:left;padding:.4rem;border-bottom:1px solid #2a3040}}a{{color:#8ab4ff}}</style>\
<h1>AETHER microkernel</h1><p>This page comes from a web server that runs as an ordinary program on the microkernel, \
on its own network driver and TCP/IP stack. Up {} s on {} processor(s), {} MiB free.</p>\
<table><tr><th>#<th>Program<th>State<th>Time used<th>Memory<th>Restarts{rows}</table><h2>Files</h2><ul>{listed}</ul>",
        all[0] / 1000,
        all[1],
        all[2] / 256
    )
}

fn respond(status: &str, kind: &str, body: &[u8]) -> Vec<u8> {
    let mut whole = format!(
        "HTTP/1.1 {status}\r\nContent-Type: {kind}\r\nContent-Length: {}\r\nX-Content-Type-Options: nosniff\r\nConnection: close\r\n\r\n",
        body.len()
    )
    .into_bytes();
    whole.extend_from_slice(body);
    whole
}

/// Answer a request once all of it is here.
fn answer(asked: &[u8]) -> Option<Vec<u8>> {
    let end = match asked.windows(4).position(|part| part == b"\r\n\r\n") {
        Some(end) => end,
        None if asked.len() > 8192 => return Some(respond("431 Too large", "text/plain", b"")),
        None => return None,
    };
    let head = String::from_utf8_lossy(&asked[..end]).into_owned();
    let mut first = head.lines().next().unwrap_or("").split(' ');
    let (method, path) = (first.next().unwrap_or(""), first.next().unwrap_or(""));
    let length = head
        .lines()
        .filter_map(|line| line.split_once(':'))
        .find(|(name, _)| name.eq_ignore_ascii_case("content-length"))
        .and_then(|(_, value)| value.trim().parse::<usize>().ok())
        .unwrap_or(0);
    if length > SHARED_SIZE - 64 {
        return Some(respond("413 Too large", "text/plain", b"a file is at most 4 MiB\n"));
    }
    let body = &asked[end + 4..];
    if body.len() < length {
        return None;
    }
    let fail = |text: &str| respond("404 Not found", "text/plain", format!("{text}\n").as_bytes());
    Some(match (method, path.strip_prefix("/files/")) {
        ("GET", None) if path == "/" => respond("200 OK", "text/html; charset=utf-8", page().as_bytes()),
        ("GET", Some(name)) => match files::read(name) {
            Ok(data) => respond("200 OK", "application/octet-stream", data),
            Err(why) => fail(why),
        },
        ("PUT", Some(name)) => match files::write(name, &body[..length]) {
            Ok(_) => respond("201 Created", "text/plain", b"stored\n"),
            Err(why) => respond("400 Bad request", "text/plain", format!("{why}\n").as_bytes()),
        },
        ("GET", None) => fail("there is no such page"),
        _ => respond("405 Not allowed", "text/plain", b"GET and PUT only\n"),
    })
}

impl Fetch {
    fn read(url: &str) -> Option<Fetch> {
        let (url, name) = url.split_once(' ')?;
        let (host, path) = url.strip_prefix("http://")?.split_once('/').unwrap_or((url.strip_prefix("http://")?, ""));
        let (host, port) = host.split_once(':').unwrap_or((host, "80"));
        let until = nanoseconds() + 30_000_000_000;
        let (host, path, name) = (host.to_string(), format!("/{path}"), name.to_string());
        let port = port.parse().ok()?;
        Some(Fetch { host, path, port, name, query: None, got: vec![], asked: false, until, result: [0; 4] })
    }

    fn finish(&mut self) {
        let head = self.got.windows(4).position(|part| part == b"\r\n\r\n");
        self.result = match head {
            Some(end) if self.got.starts_with(b"HTTP/1.") && self.got.get(9..12) == Some(b"200") => {
                let body = &self.got[end + 4..];
                match files::write(&self.name, body) {
                    Ok(_) => [1, body.len() as u64, 0, 0],
                    Err(_) => [2, 3, 0, 0],
                }
            }
            Some(_) => [2, 2, 0, 0],
            None => [2, 1, 0, 0],
        };
        self.got = vec![];
    }
}

pub fn run(memory: u64, offset: u64) -> ! {
    let Some(device) = Virtio::start(memory, offset, 1 << 5, 2, QUEUE) else { crash() };
    let mut mac = [0u8; 6];
    for (index, byte) in mac.iter_mut().enumerate() {
        *byte = load(device.registers + 0x100 + index);
    }
    let mut card = Card { device, ready: None, moved: [0; 2] };
    for slot in 0..RECEIVED {
        store(DMA + place(slot), 0u64);
        card.device.offer(0, slot, &[(place(slot), ROOM as u32, true)]);
    }
    let now = || Instant::from_micros((nanoseconds() / 1000) as i64);
    let mut config = Config::new(EthernetAddress(mac).into());
    let mut seed = [0u8; 8];
    crate::random(&mut seed);
    config.random_seed = u64::from_le_bytes(seed);
    let mut stack = Interface::new(config, &mut card, now());
    let mut sockets = SocketSet::new(vec![]);
    let address = sockets.add(dhcpv4::Socket::new());
    let names = sockets.add(dns::Socket::new(&[], vec![]));
    let new = |size| tcp::Socket::new(tcp::SocketBuffer::new(vec![0; 65535]), tcp::SocketBuffer::new(vec![0; size]));
    let outside = sockets.add(new(32768));
    let mut visits: Vec<Visit> = (0..4)
        .map(|_| Visit { socket: sockets.add(new(16384)), asked: vec![], answer: vec![], sent: 0 })
        .collect();
    let (mut url, mut fetch): (Vec<u8>, Option<Fetch>) = (vec![], None);
    let mut gateway = [0u8; 4];
    system(13, [2, 0, 1, 0, 0, 0]);
    loop {
        stack.poll(now(), &mut card, &mut sockets);
        match sockets.get_mut::<dhcpv4::Socket>(address).poll() {
            Some(dhcpv4::Event::Configured(found)) => {
                stack.update_ip_addrs(|list| {
                    list.clear();
                    let _ = list.push(IpCidr::Ipv4(found.address));
                });
                if let Some(router) = found.router {
                    let _ = stack.routes_mut().add_default_ipv4_route(router);
                    gateway = router.octets();
                }
                let servers: Vec<IpAddress> = found.dns_servers.iter().map(|one| IpAddress::Ipv4(*one)).collect();
                sockets.get_mut::<dns::Socket>(names).update_servers(&servers);
            }
            Some(dhcpv4::Event::Deconfigured) => stack.update_ip_addrs(|list| list.clear()),
            None => {}
        }
        for visit in &mut visits {
            serve(sockets.get_mut::<tcp::Socket>(visit.socket), visit);
        }
        if let Some(work) = fetch.as_mut().filter(|work| work.result[0] == 0) {
            advance(work, &mut stack, &mut sockets, names, outside);
        }
        stack.poll(now(), &mut card, &mut sockets);
        let wait = stack.poll_delay(now(), &sockets).map_or(200, |delay| delay.total_millis().min(200));
        let message = receive_for(0, wait.max(1));
        if message.status != 0 {
            continue;
        }
        if message.badge == SIGNAL {
            card.device.seen();
            system(13, [2, 0, 1, 0, 0, 0]);
            continue;
        }
        let [kind, size, a, b] = message.words;
        let answer = match kind {
            STATUS => {
                let me = stack.ipv4_addr().map_or([0; 4], |address| address.octets());
                [u32::from_be_bytes(me) as u64, u32::from_be_bytes(gateway) as u64, card.moved[0], card.moved[1]]
            }
            TEXT if url.len() < 512 => {
                unpack(&[size.min(16), a, b, 0], &mut url);
                [0; 4]
            }
            FETCH => {
                let wanted = Fetch::read(&text(&url));
                url.clear();
                let good = wanted.is_some();
                sockets.get_mut::<tcp::Socket>(outside).abort();
                fetch = wanted;
                [if good { 0 } else { 1 }, 0, 0, 0]
            }
            99 => crash(), // only `crash network` asks for this
            RESULT => fetch.as_ref().map_or([2, 0, 0, 0], |work| work.result),
            _ => [1, 0, 0, 0],
        };
        reply(answer, 0);
    }
}

fn serve(socket: &mut tcp::Socket, visit: &mut Visit) {
    if !socket.is_open() {
        (visit.asked, visit.answer, visit.sent) = (vec![], vec![], 0);
        socket.set_timeout(Some(smoltcp::time::Duration::from_secs(20)));
        socket.set_ack_delay(None);
        let _ = socket.listen(PORT);
        return;
    }
    if visit.answer.is_empty() {
        while socket.can_recv() && visit.asked.len() <= SHARED_SIZE + 8192 {
            let _ = socket.recv(|data| (data.len(), visit.asked.extend_from_slice(data)));
        }
        if let Some(found) = answer(&visit.asked) {
            (visit.answer, visit.asked) = (found, vec![]);
        } else if !socket.may_recv() && socket.may_send() {
            socket.close();
        }
    }
    if !visit.answer.is_empty() && socket.can_send() {
        visit.sent += socket.send_slice(&visit.answer[visit.sent..]).unwrap_or(0);
        if visit.sent == visit.answer.len() {
            socket.close();
        }
    }
}

fn advance(work: &mut Fetch, stack: &mut Interface, sockets: &mut SocketSet, names: SocketHandle, outside: SocketHandle) {
    if nanoseconds() > work.until {
        sockets.get_mut::<tcp::Socket>(outside).abort();
        work.result = [2, 4, 0, 0];
        return;
    }
    let state = sockets.get::<tcp::Socket>(outside).state();
    if !work.asked && state == tcp::State::Closed {
        let target = match (work.host.parse::<core::net::Ipv4Addr>(), work.query) {
            (Ok(address), _) => Some(IpAddress::Ipv4(address)),
            (_, None) => {
                let socket = sockets.get_mut::<dns::Socket>(names);
                match socket.start_query(stack.context(), &work.host, DnsQueryType::A) {
                    Ok(query) => work.query = Some(query),
                    Err(_) => work.result = [2, 5, 0, 0],
                }
                None
            }
            (_, Some(query)) => match sockets.get_mut::<dns::Socket>(names).get_query_result(query) {
                Ok(found) => found.first().copied(),
                Err(dns::GetQueryResultError::Pending) => None,
                Err(_) => {
                    work.result = [2, 5, 0, 0];
                    None
                }
            },
        };
        if let Some(target) = target {
            let mut port = [0u8; 2];
            crate::random(&mut port);
            let from = 49152 + u16::from_le_bytes(port) % 16000;
            let socket = sockets.get_mut::<tcp::Socket>(outside);
            work.asked = socket.connect(stack.context(), (target, work.port), from).is_ok();
        }
        return;
    }
    let socket = sockets.get_mut::<tcp::Socket>(outside);
    if work.asked && socket.may_send() && !work.path.is_empty() {
        let request = format!("GET {} HTTP/1.0\r\nHost: {}\r\nConnection: close\r\n\r\n", work.path, work.host);
        if socket.send_slice(request.as_bytes()).is_ok() {
            work.path = String::new();
        }
    }
    while socket.can_recv() {
        let _ = socket.recv(|data| (data.len(), work.got.extend_from_slice(data)));
    }
    if work.got.len() > SHARED_SIZE {
        socket.abort();
        work.result = [2, 3, 0, 0];
    } else if work.path.is_empty() && !socket.may_recv() {
        socket.close();
        work.finish();
    } else if work.asked && socket.state() == tcp::State::Closed {
        work.result = [2, 1, 0, 0];
    }
}
