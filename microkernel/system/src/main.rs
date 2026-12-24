//! The live system on the AETHER microkernel: a shell, files that survive a power cut, a web server on a real
//! network stack, and programs in WebAssembly. Every part is an ordinary program with only what it was given;
//! when one crashes, the supervisor starts it again and the others go on.
//!
//! Slots every program starts with: 0 where it listens, 1 the console, 3 files, 4 network, 5 random numbers,
//! 6 the date. Drivers have their interrupt in slot 2.

#![no_std]
#![no_main]

extern crate alloc;

mod apps;
#[path = "../../user/src/drivers.rs"]
#[allow(dead_code)]
mod drivers;
mod files;
mod net;
#[allow(dead_code)] // the kernel uses the rest
mod roles;
mod shell;
mod terminal;

use alloc::string::String;
use core::arch::asm;
use core::fmt::Write;
use linked_list_allocator::LockedHeap;
use roles::*;

core::arch::global_asm!(
    ".section .text.boot, \"ax\"",
    ".global _start",
    "_start:",
    "b main"
);

pub const DEVICE: usize = 0x10_0018_0000;
pub const SHARED: usize = 0x10_1000_0000;
pub const SHARED_SIZE: usize = SHARED_PAGES * 4096;
pub const SIGNAL: u64 = 0x516;
pub const FAULT: u64 = 0xFA17;
pub const NAMES: [&str; 9] = [
    "supervisor", "terminal", "shell", "apps", "apps (background)", "disk and files", "network", "random numbers",
    "clock",
];

#[global_allocator]
static HEAP: LockedHeap = LockedHeap::empty();

#[derive(Clone, Copy)]
pub struct Reply {
    pub status: u64,
    pub badge: u64,
    pub words: [u64; 4],
}

pub fn system(number: u64, a: [u64; 6]) -> Reply {
    let (status, badge, w0, w1, w2, w3);
    unsafe {
        asm!("svc #0", in("x8") number,
            inlateout("x0") a[0] => status, inlateout("x1") a[1] => badge, inlateout("x2") a[2] => w0,
            inlateout("x3") a[3] => w1, inlateout("x4") a[4] => w2, inlateout("x5") a[5] => w3,
            lateout("x6") _, options(nostack));
    }
    Reply { status, badge, words: [w0, w1, w2, w3] }
}
pub fn send(slot: u64, w: [u64; 4]) -> u64 {
    system(1, [slot, w[0], w[1], w[2], w[3], 0]).status
}
pub fn receive(slot: u64) -> Reply {
    system(2, [slot, 0, 0, 0, 0, 0])
}
pub fn receive_for(slot: u64, ticks: u64) -> Reply {
    system(2, [slot, ticks.max(1), 0, 0, 0, 0])
}
pub fn call(slot: u64, w: [u64; 4]) -> Reply {
    system(3, [slot, w[0], w[1], w[2], w[3], 0])
}
pub fn reply(w: [u64; 4], _grant: u64) {
    system(4, [w[0], w[1], w[2], w[3], 0, 0]);
}
pub fn sleep(ticks: u64) {
    system(5, [ticks, 0, 0, 0, 0, 0]);
}

pub fn nanoseconds() -> u64 {
    let (count, hz): (u64, u64);
    unsafe { asm!("isb", "mrs {}, cntvct_el0", "mrs {}, cntfrq_el0", out(reg) count, out(reg) hz) };
    (count as u128 * 1_000_000_000 / hz as u128) as u64
}

/// Seconds since 1970, or since the board started when it has no clock.
pub fn date() -> u64 {
    let found = call(6, [1, 0, 0, 0]);
    if found.status == 0 { found.words[1] } else { nanoseconds() / 1_000_000_000 }
}

pub fn random(bytes: &mut [u8]) {
    for part in bytes.chunks_mut(24) {
        let found = call(5, [1, 0, 0, 0]);
        let mut words = [found.words[1], found.words[2], found.words[3]];
        if found.status != 0 || found.words[0] != 0 {
            words = [nanoseconds().wrapping_mul(0x9E37_79B9_7F4A_7C15); 3]; // good enough for port numbers only
        }
        for (index, byte) in part.iter_mut().enumerate() {
            *byte = (words[index / 8] >> (index % 8 * 8)) as u8;
        }
    }
}

/// Pack up to 24 bytes behind a length, which is how text travels in registers.
pub fn pack(part: &[u8]) -> [u64; 4] {
    let mut words = [part.len() as u64, 0, 0, 0];
    for (index, byte) in part.iter().take(24).enumerate() {
        words[1 + index / 8] |= (*byte as u64) << (index % 8 * 8);
    }
    words
}
pub fn unpack(words: &[u64; 4], into: &mut impl Extend<u8>) {
    let count = (words[0] as usize & 0xFF).min(24);
    into.extend((0..count).map(|index| (words[1 + index / 8] >> (index % 8 * 8)) as u8));
}

pub struct Console;
impl Write for Console {
    fn write_str(&mut self, text: &str) -> core::fmt::Result {
        print(text.as_bytes());
        Ok(())
    }
}
pub fn print(bytes: &[u8]) {
    for part in bytes.chunks(24) {
        call(1, pack(part));
    }
}
#[macro_export]
macro_rules! say {
    ($($part:tt)*) => {{ use core::fmt::Write; let _ = write!($crate::Console, $($part)*); }};
}

pub fn shared() -> &'static mut [u8] {
    unsafe { core::slice::from_raw_parts_mut(SHARED as *mut u8, SHARED_SIZE) }
}

/// Ask for memory from the kernel and use it as this program's heap.
fn start_heap(pages: usize) {
    let found = system(11, [pages as u64, 0, 0, 0, 0, 0]);
    if found.status == 0 {
        unsafe { HEAP.lock().init(found.badge as *mut u8, pages * 4096) };
    }
}

fn supervisor() -> ! {
    loop {
        let message = receive(0);
        let id = message.words[0] as usize;
        if message.badge == FAULT && id < NAMES.len() {
            let [_, reason, address, pc] = message.words;
            say!("\r\n[{} crashed (reason {reason:#x} at {address:#x}, code {pc:#x}) and was started again]\r\n", NAMES[id]);
            system(8, [6 + id as u64, 0, 0, 0, 0, 0]);
        } else if message.badge == SHELL as u64 && (TERMINAL..NAMES.len()).contains(&id) && id != SHELL {
            system(8, [6 + id as u64, 0, 0, 0, 0, 0]);
        }
    }
}

#[no_mangle]
extern "C" fn main(id: usize, starts: u64, first: u64, second: u64) -> ! {
    match id {
        SUPERVISOR => supervisor(),
        TERMINAL => terminal::run(),
        SHELL => {
            start_heap(1024);
            shell::run(starts, first)
        }
        APPS | APPS2 => {
            start_heap(8192);
            apps::run(id == APPS2)
        }
        DISK => {
            start_heap(512);
            files::run(first, second)
        }
        NETWORK => {
            start_heap(3072);
            net::run(first, second)
        }
        RANDOM => drivers::random(first, second),
        _ => drivers::clock(),
    }
}

pub fn text(bytes: &[u8]) -> String {
    String::from_utf8_lossy(bytes).into_owned()
}

#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    unsafe { asm!("brk #1", options(noreturn)) }
}
