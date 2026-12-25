//! The shell: how a person uses the system.

use crate::*;
use alloc::vec::Vec;

const HELP: &str = "\
  ps                 what is running, on which processor, and its memory\r\n\
  apps               programs that are built in\r\n\
  run NAME [words]   run a program, built in or a .wasm file; end with & for the background\r\n\
  ls, cat, rm        list, show and delete files\r\n\
  write NAME text    store text in a file\r\n\
  fetch URL NAME     download over http into a file\r\n\
  net                addresses and traffic\r\n\
  crash NAME         break a program on purpose and watch it come back\r\n\
  date, uptime, random, df, clear, poweroff\r\n\
Ctrl-C stops a running program. Up and down recall what you typed.\r\n";

struct Line {
    past: Vec<String>,
}

impl Line {
    fn read(&mut self) -> String {
        let (mut line, mut at) = (String::new(), self.past.len());
        loop {
            match terminal::byte() {
                b'\r' | b'\n' => {
                    print(b"\r\n");
                    if !line.is_empty() && self.past.last() != Some(&line) {
                        self.past.push(line.clone());
                        if self.past.len() > 50 {
                            self.past.remove(0);
                        }
                    }
                    return line;
                }
                8 | 127 => {
                    if line.pop().is_some() {
                        print(b"\x08 \x08");
                    }
                }
                3 => {
                    print(b"^C\r\n");
                    return String::new();
                }
                27 => {
                    let (a, b) = (terminal::byte(), terminal::byte());
                    let step = match (a, b) {
                        (b'[', b'A') if at > 0 => at - 1,
                        (b'[', b'B') if at < self.past.len() => at + 1,
                        _ => continue,
                    };
                    at = step;
                    for _ in 0..line.len() {
                        print(b"\x08 \x08");
                    }
                    line = self.past.get(at).cloned().unwrap_or_default();
                    print(line.as_bytes());
                }
                byte if (32..127).contains(&byte) && line.len() < 200 => {
                    line.push(byte as char);
                    print(&[byte]);
                }
                _ => {}
            }
        }
    }
}

fn observe(id: u64) -> [u64; 4] {
    system(14, [2, id, 0, 0, 0, 0]).words
}

fn address(number: u64) -> String {
    let [a, b, c, d] = (number as u32).to_be_bytes();
    alloc::format!("{a}.{b}.{c}.{d}")
}

fn processes() {
    say!("  #  program              state     cpu     time      memory  restarts\r\n");
    for (id, name) in NAMES.iter().enumerate() {
        let [state, ticks, pages, core] = observe(id as u64);
        if state >> 8 == 0 {
            continue;
        }
        let shown = ["stopped", "running", "ready", "waiting", "busy"][(state & 7) as usize];
        let core = if core == u64::MAX { String::from("-") } else { alloc::format!("{core}") };
        say!(
            "{id:3}  {name:20} {shown:9} {core:3} {:6}.{:03} s {:6} KiB {:6}\r\n",
            ticks / 1000,
            ticks % 1000,
            pages * 4,
            (state >> 8) - 1
        );
    }
    let [_, cores, free, _] = observe(u64::MAX);
    say!("{cores} processor(s), {} MiB of memory free\r\n", free / 256);
}

/// Pass a command line on, and for the foreground wait until it ends or Ctrl-C.
fn start(line: &str) {
    let background = line.ends_with('&');
    let line = line.trim_end_matches('&').trim();
    let slot = 6 + if background { APPS2 } else { APPS } as u64;
    while receive_for(0, 1).status == 0 {} // forget a Ctrl-C from before
    let parts: Vec<&[u8]> = line.as_bytes().chunks(24).collect();
    for (index, part) in parts.iter().enumerate() {
        let mut words = pack(part);
        words[0] |= u64::from(index + 1 == parts.len()) << 8;
        if background {
            // Never wait for a busy background program.
            if index == 0 && observe(APPS2 as u64)[0] & 7 != 3 {
                say!("the background is busy; stop it with: kill apps2\r\n");
                return;
            }
        }
        send(slot, words);
    }
    if background {
        return;
    }
    loop {
        let message = receive(0);
        if message.badge == SIGNAL {
            send(8, [APPS as u64, 0, 0, 0]);
            sleep(20);
            call(1, [terminal::TAKE, 24, 0, 0]); // the Ctrl-C itself
            say!("\r\n[stopped]\r\n");
            return;
        }
        if message.badge == APPS as u64 {
            return;
        }
    }
}

fn fetch(url: &str, name: &str) -> Result<u64, &'static str> {
    let line = alloc::format!("{url} {name}");
    for part in line.as_bytes().chunks(16) {
        let words = pack(part);
        if call(4, [net::TEXT, words[0], words[1], words[2]]).status != 0 {
            return Err("this machine has no network");
        }
    }
    if call(4, [net::FETCH, 0, 0, 0]).words[0] != 0 {
        return Err("write it like: fetch http://example.com/ page.html");
    }
    loop {
        let found = call(4, [net::RESULT, 0, 0, 0]);
        match (found.status, found.words[0], found.words[1]) {
            (0, 0, _) => sleep(50),
            (0, 1, size) => return Ok(size),
            (0, _, 2) => return Err("the server did not have it"),
            (0, _, 3) => return Err("it could not be stored; files are up to 4 MiB"),
            (0, _, 4) => return Err("it took too long"),
            (0, _, 5) => return Err("there is no such address"),
            _ => return Err("the connection failed"),
        }
    }
}

fn obey(line: &str) -> Result<(), &'static str> {
    let (word, rest) = line.trim().split_once(' ').unwrap_or((line.trim(), ""));
    let rest = rest.trim();
    match word {
        "" => {}
        "help" | "?" => print(HELP.as_bytes()),
        "ps" | "top" => processes(),
        "apps" => {
            for (name, what, program) in apps::BUILT_IN {
                say!("  {name:12} {what} ({} bytes)\r\n", program.len());
            }
        }
        "run" if !rest.is_empty() => start(rest),
        "ls" => {
            for (name, size, at) in files::list()? {
                say!("  {name:32} {size:8} bytes  {at}\r\n");
            }
        }
        "cat" => {
            let data = files::read(rest)?;
            for byte in &data[..data.len().min(8192)] {
                match byte {
                    b'\n' => print(b"\r\n"),
                    b'\t' | 32..=126 => print(&[*byte]),
                    _ => print(b"."),
                }
            }
            print(b"\r\n");
        }
        "write" => {
            let (name, words) = rest.split_once(' ').ok_or("write NAME text")?;
            files::write(name, alloc::format!("{words}\n").as_bytes())?;
        }
        "rm" => {
            files::remove(rest)?;
        }
        "df" => {
            let (used, all, saves) = files::room()?;
            say!("  {} of {} KiB used; the index was replaced {saves} times\r\n", used >> 10, all >> 10);
        }
        "fetch" => {
            let (url, name) = rest.split_once(' ').ok_or("fetch URL NAME")?;
            say!("  stored {} bytes in {name}\r\n", fetch(url, name)?);
        }
        "net" => {
            let found = call(4, [net::STATUS, 0, 0, 0]);
            if found.status != 0 {
                return Err("this machine has no network");
            }
            let [me, router, received, sent] = found.words;
            say!("  address {}  router {}\r\n  {received} bytes in, {sent} bytes out\r\n", address(me), address(router));
            say!("  the web server listens on port 80\r\n");
        }
        "crash" | "kill" => {
            let id = NAMES
                .iter()
                .position(|name| !rest.is_empty() && name.starts_with(rest))
                .or_else(|| (rest == "apps2").then_some(APPS2))
                .filter(|id| *id != SHELL && *id != SUPERVISOR)
                .ok_or("choose one from ps, except the supervisor and the shell")?;
            if word == "crash" && (DISK..=TIME).contains(&id) {
                call([3, 4, 5, 6][id - DISK], [99, 0, 0, 0]);
            } else {
                send(8, [id as u64, 0, 0, 0]);
            }
            sleep(50);
        }
        "date" => {
            let now = date();
            let (days, rest) = (now / 86400, now % 86400);
            // Civil date from days since 1970, by Howard Hinnant's method.
            let z = days + 719_468;
            let (era, doe) = (z / 146_097, z % 146_097);
            let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
            let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
            let mp = (5 * doy + 2) / 153;
            let (day, month) = (doy - (153 * mp + 2) / 5 + 1, if mp < 10 { mp + 3 } else { mp - 9 });
            let year = yoe + era * 400 + u64::from(month <= 2);
            say!("  {year}-{month:02}-{day:02} {:02}:{:02}:{:02} UTC\r\n", rest / 3600, rest / 60 % 60, rest % 60);
        }
        "uptime" => say!("  {} s\r\n", observe(u64::MAX)[0] / 1000),
        "random" => {
            let mut bytes = [0u8; 16];
            random(&mut bytes);
            for byte in bytes {
                say!("{byte:02x}");
            }
            print(b"\r\n");
        }
        "clear" => print(b"\x1b[2J\x1b[H"),
        "poweroff" | "exit" => {
            system(9, [7, 0, 0, 0, 0, 0]);
        }
        _ => return Err("no such command; try: help"),
    }
    Ok(())
}

pub fn run(starts: u64, _devices: u64) -> ! {
    if starts == 0 {
        sleep(30); // let the others begin
        let [_, cores, free, _] = observe(u64::MAX);
        print(b"\r\n\x1b[1mAETHER microkernel\x1b[0m\r\n");
        say!("{cores} processor(s), {} MiB free. Every program is on its own: try `crash network`.\r\n", free / 256);
        print(b"Type `help` for commands, `run life` for something to look at.\r\n");
    }
    let mut line = Line { past: Vec::new() };
    loop {
        print(b"\r\n\x1b[36maether>\x1b[0m ");
        let typed = line.read();
        if let Err(why) = obey(&typed) {
            say!("  {why}\r\n");
        }
    }
}
