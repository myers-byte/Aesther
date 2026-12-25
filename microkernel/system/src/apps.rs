//! WebAssembly programs. Each runs inside an interpreter, inside a task that holds no device: two walls.
//! They speak WASI, so anything that C, C++, Rust, Zig, Go or Swift compiles to `wasm32-wasi` can run.

use crate::*;
use alloc::string::ToString;
use alloc::vec;
use alloc::vec::Vec;
use wasmi::{Caller, Config, Engine, Error, Extern, Linker, Memory, Module, Store};

pub const BUILT_IN: [(&str, &str, &[u8]); 5] = [
    ("hello", "says hello, and what it runs on", include_bytes!(env!("APP_hello"))),
    ("primes", "counts primes and measures the speed", include_bytes!(env!("APP_primes"))),
    ("life", "Conway's game of life", include_bytes!(env!("APP_life"))),
    ("mandelbrot", "draws the set in letters", include_bytes!(env!("APP_mandelbrot"))),
    ("guess", "a guessing game", include_bytes!(env!("APP_guess"))),
];
const NO: i32 = 8; // WASI's "bad file descriptor"
const ENDED: &str = "ended with ";

struct Host {
    arguments: Vec<u8>, // each ends with a zero
    count: u32,
    typed: Vec<u8>,
    line: Vec<u8>,
    quiet: bool,
}

fn memory(caller: &Caller<Host>) -> Result<Memory, Error> {
    caller.get_export("memory").and_then(Extern::into_memory).ok_or_else(|| Error::new("the program has no memory"))
}
fn number(caller: &Caller<Host>, at: u32) -> Result<u32, Error> {
    let mut raw = [0; 4];
    memory(caller)?.read(caller, at as usize, &mut raw).map_err(|_| Error::new("outside its memory"))?;
    Ok(u32::from_le_bytes(raw))
}
fn put(caller: &mut Caller<Host>, at: u32, bytes: &[u8]) -> Result<(), Error> {
    memory(caller)?.write(caller, at as usize, bytes).map_err(|_| Error::new("outside its memory"))
}
fn get(caller: &Caller<Host>, at: u32, size: u32) -> Result<Vec<u8>, Error> {
    if size > 1 << 20 {
        return Err(Error::new("too much at once"));
    }
    let mut bytes = vec![0; size as usize];
    memory(caller)?.read(caller, at as usize, &mut bytes).map_err(|_| Error::new("outside its memory"))?;
    Ok(bytes)
}

/// Print, turning line ends into what a terminal expects.
fn show(bytes: &[u8]) {
    let mut out = Vec::with_capacity(bytes.len() + 16);
    for byte in bytes {
        if *byte == b'\n' {
            out.push(b'\r');
        }
        out.push(*byte);
    }
    print(&out);
}

fn connect(linker: &mut Linker<Host>) -> Result<(), Error> {
    const W: &str = "wasi_snapshot_preview1";
    linker
        .func_wrap(W, "fd_write", |mut caller: Caller<Host>, fd: i32, parts: u32, count: u32, wrote: u32| -> Result<i32, Error> {
            if !(1..=2).contains(&fd) {
                return Ok(NO);
            }
            let mut total = 0u32;
            for index in 0..count.min(64) {
                let (at, size) = (number(&caller, parts + index * 8)?, number(&caller, parts + index * 8 + 4)?);
                let bytes = get(&caller, at, size)?;
                if !caller.data().quiet {
                    show(&bytes);
                }
                total += size;
            }
            put(&mut caller, wrote, &total.to_le_bytes())?;
            Ok(0)
        })?
        .func_wrap(W, "fd_read", |mut caller: Caller<Host>, fd: i32, parts: u32, _: u32, read: u32| -> Result<i32, Error> {
            if fd != 0 || caller.data().quiet {
                put(&mut caller, read, &[0; 4])?;
                return Ok(if fd == 0 { 0 } else { NO });
            }
            while caller.data().typed.is_empty() {
                match terminal::byte() {
                    b'\r' | b'\n' => {
                        print(b"\r\n");
                        let mut line = core::mem::take(&mut caller.data_mut().line);
                        line.push(b'\n');
                        caller.data_mut().typed = line;
                    }
                    8 | 127 => {
                        if caller.data_mut().line.pop().is_some() {
                            print(b"\x08 \x08");
                        }
                    }
                    byte if byte >= 32 => {
                        caller.data_mut().line.push(byte);
                        print(&[byte]);
                    }
                    _ => {}
                }
            }
            let (at, size) = (number(&caller, parts)?, number(&caller, parts + 4)?);
            let count = caller.data().typed.len().min(size as usize);
            let bytes: Vec<u8> = caller.data_mut().typed.drain(..count).collect();
            put(&mut caller, at, &bytes)?;
            put(&mut caller, read, &(count as u32).to_le_bytes())?;
            Ok(0)
        })?
        .func_wrap(W, "proc_exit", |code: i32| -> Result<(), Error> { Err(Error::i32_exit(code)) })?
        .func_wrap(W, "random_get", |mut caller: Caller<Host>, at: u32, size: u32| -> Result<i32, Error> {
            let mut bytes = vec![0; size.min(65536) as usize];
            random(&mut bytes);
            put(&mut caller, at, &bytes)?;
            Ok(0)
        })?
        .func_wrap(W, "clock_time_get", |mut caller: Caller<Host>, which: i32, _: i64, at: u32| -> Result<i32, Error> {
            let now = if which == 0 { date() * 1_000_000_000 } else { nanoseconds() };
            put(&mut caller, at, &now.to_le_bytes())?;
            Ok(0)
        })?
        .func_wrap(W, "args_sizes_get", |mut caller: Caller<Host>, count: u32, size: u32| -> Result<i32, Error> {
            let (known, bytes) = (caller.data().count, caller.data().arguments.len() as u32);
            put(&mut caller, count, &known.to_le_bytes())?;
            put(&mut caller, size, &bytes.to_le_bytes())?;
            Ok(0)
        })?
        .func_wrap(W, "args_get", |mut caller: Caller<Host>, list: u32, into: u32| -> Result<i32, Error> {
            let bytes = caller.data().arguments.clone();
            put(&mut caller, into, &bytes)?;
            let (mut at, mut start) = (list, into);
            for (index, byte) in bytes.iter().enumerate() {
                if *byte == 0 {
                    put(&mut caller, at, &start.to_le_bytes())?;
                    (at, start) = (at + 4, into + index as u32 + 1);
                }
            }
            Ok(0)
        })?
        .func_wrap(W, "environ_sizes_get", |mut caller: Caller<Host>, count: u32, size: u32| -> Result<i32, Error> {
            put(&mut caller, count, &[0; 4])?;
            put(&mut caller, size, &[0; 4])?;
            Ok(0)
        })?
        .func_wrap(W, "environ_get", |_: u32, _: u32| 0i32)?
        .func_wrap(W, "fd_close", |_: i32| 0i32)?
        .func_wrap(W, "fd_seek", |_: i32, _: i64, _: i32, _: u32| 29i32)?
        .func_wrap(W, "fd_fdstat_get", |mut caller: Caller<Host>, fd: i32, at: u32| -> Result<i32, Error> {
            if !(0..=2).contains(&fd) {
                return Ok(NO);
            }
            let mut told = [0u8; 24];
            told[0] = 2; // a terminal
            told[8] = 0x40 | 2; // may be read and written
            put(&mut caller, at, &told)?;
            Ok(0)
        })?
        .func_wrap(W, "fd_fdstat_set_flags", |_: i32, _: i32| 0i32)?
        .func_wrap(W, "fd_prestat_get", |_: i32, _: u32| NO)?
        .func_wrap(W, "fd_prestat_dir_name", |_: i32, _: u32, _: u32| NO)?
        .func_wrap(W, "sched_yield", || {
            sleep(1);
            0i32
        })?
        .func_wrap("aether", "sleep_ms", |ticks: u32| sleep(ticks.clamp(1, 60_000) as u64))?
        .func_wrap("aether", "store", |caller: Caller<Host>, name: u32, length: u32, at: u32, size: u32| -> Result<i32, Error> {
            let (name, data) = (get(&caller, name, length)?, get(&caller, at, size)?);
            Ok(files::write(&text(&name), &data).map_or(-1, |_| 0))
        })?
        .func_wrap("aether", "load", |mut caller: Caller<Host>, name: u32, length: u32, at: u32, room: u32| -> Result<i32, Error> {
            let name = get(&caller, name, length)?;
            let Ok(data) = files::read(&text(&name)) else { return Ok(-1) };
            put(&mut caller, at, &data[..data.len().min(room as usize)])?;
            Ok(data.len() as i32)
        })?;
    Ok(())
}

fn execute(line: &str, quiet: bool) -> Result<String, String> {
    let name = line.split(' ').next().unwrap_or("");
    let program: Vec<u8> = match BUILT_IN.iter().find(|(known, ..)| *known == name) {
        Some((_, _, program)) => program.to_vec(),
        None => match files::read(name) {
            Err(_) if !name.ends_with(".wasm") => files::read(&alloc::format!("{name}.wasm")),
            found => found,
        }
        .map_err(|why| alloc::format!("{name}: {why}"))?
        .to_vec(),
    };
    let mut config = Config::default();
    config.set_max_stack_height(256 * 1024);
    let engine = Engine::new(&config);
    let module = Module::new(&engine, &program).map_err(|error| error.to_string())?;
    drop(program);
    let mut arguments: Vec<u8> = line.split(' ').filter(|part| !part.is_empty()).collect::<Vec<_>>().join("\0").into_bytes();
    arguments.push(0);
    let count = arguments.iter().filter(|byte| **byte == 0).count() as u32;
    let mut store = Store::new(&engine, Host { arguments, count, typed: vec![], line: vec![], quiet });
    let mut linker = Linker::new(&engine);
    connect(&mut linker).map_err(|error| error.to_string())?;
    let started = nanoseconds();
    let instance = linker.instantiate_and_start(&mut store, &module).map_err(|error| error.to_string())?;
    let begin = instance.get_typed_func::<(), ()>(&store, "_start").map_err(|_| "it has no _start; build it for wasm32-wasi".to_string())?;
    let done = begin.call(&mut store, ());
    let took = (nanoseconds() - started) / 1_000_000;
    match done {
        Ok(()) => Ok(alloc::format!("finished in {took} ms")),
        Err(error) => match error.i32_exit_status() {
            Some(0) => Ok(alloc::format!("finished in {took} ms")),
            Some(code) => Err(alloc::format!("{ENDED}{code}")),
            None => Err(error.to_string()),
        },
    }
}

/// Takes a command line in pieces, runs it, and tells the shell when it is over.
pub fn run(quiet: bool) -> ! {
    let mut line = Vec::new();
    loop {
        let words = receive(0).words;
        unpack(&words, &mut line);
        if words[0] >> 8 & 1 == 0 {
            continue; // there is more
        }
        let told = execute(&text(&core::mem::take(&mut line)), quiet);
        let (code, said) = match &told {
            Ok(said) => (0, said),
            Err(said) => (1, said),
        };
        say!("\r\n[{}{said}]\r\n", if quiet { "background: " } else { "" });
        send(7, [code, 0, 0, 0]);
    }
}
