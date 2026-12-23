//! The first user programs: a supervisor, a console driver, a server, a client, an intruder and a CPU hog.
//! Together they are the kernel's acceptance test; the supervisor reports what it observed.

#![no_std]
#![no_main]

mod drivers;

use core::arch::asm;
use core::fmt::Write;

core::arch::global_asm!(
    ".section .text.boot, \"ax\"",
    ".global _start",
    "_start:",
    "b main"
);

const DEVICE: usize = 0x10_0018_0000;
const ROUNDS: u64 = 20_000;
const E_CAP: u64 = 1;

#[derive(Clone, Copy)]
struct Reply {
    status: u64,
    badge: u64,
    words: [u64; 4],
    granted: u64,
}

fn system(number: u64, a: [u64; 6]) -> Reply {
    let (status, badge, w0, w1, w2, w3, granted);
    unsafe {
        asm!("svc #0", in("x8") number,
            inlateout("x0") a[0] => status, inlateout("x1") a[1] => badge, inlateout("x2") a[2] => w0,
            inlateout("x3") a[3] => w1, inlateout("x4") a[4] => w2, inlateout("x5") a[5] => w3,
            lateout("x6") granted, options(nostack));
    }
    Reply {
        status,
        badge,
        words: [w0, w1, w2, w3],
        granted,
    }
}
fn send(slot: u64, w: [u64; 4]) {
    system(1, [slot, w[0], w[1], w[2], w[3], 0]);
}
fn receive(slot: u64) -> Reply {
    system(2, [slot, 0, 0, 0, 0, 0])
}
fn call(slot: u64, w: [u64; 4]) -> Reply {
    system(3, [slot, w[0], w[1], w[2], w[3], 0])
}
fn reply(w: [u64; 4], grant: u64) {
    system(4, [w[0], w[1], w[2], w[3], grant, 0]);
}
fn sleep(ticks: u64) {
    system(5, [ticks, 0, 0, 0, 0, 0]);
}
fn copy(slot: u64, to: u64, rights: u64, badge: u64) -> u64 {
    system(6, [slot, to, rights, badge, 0, 0]).status
}

fn nanoseconds() -> u64 {
    let (count, hz): (u64, u64);
    unsafe { asm!("isb", "mrs {}, cntvct_el0", "mrs {}, cntfrq_el0", out(reg) count, out(reg) hz) };
    (count as u128 * 1_000_000_000 / hz as u128) as u64
}

/// Text goes to the console driver, 24 bytes a message.
struct Console;
impl Write for Console {
    fn write_str(&mut self, text: &str) -> core::fmt::Result {
        for part in text.as_bytes().chunks(24) {
            let mut words = [part.len() as u64, 0, 0, 0];
            for (index, byte) in part.iter().enumerate() {
                words[1 + index / 8] |= (*byte as u64) << (index % 8 * 8);
            }
            call(1, words);
        }
        Ok(())
    }
}

fn console_driver() -> ! {
    loop {
        let message = receive(0);
        for index in 0..message.words[0].min(24) as usize {
            let byte = (message.words[1 + index / 8] >> (index % 8 * 8)) as u8;
            unsafe { core::ptr::write_volatile(DEVICE as *mut u32, byte as u32) };
        }
        reply([0; 4], 0);
    }
}

fn server() -> ! {
    loop {
        let message = receive(0);
        reply([message.words[0] + 1, message.badge, 0, 0], 0);
    }
}

fn client() -> ! {
    let access = call(0, [1, 0, 0, 0]).granted; // ask the supervisor for access to the server
    let begin = nanoseconds();
    for round in 0..ROUNDS {
        let answer = call(access, [round, 0, 0, 0]);
        if answer.status != 0 || answer.words[0] != round + 1 || answer.words[1] != 33 {
            send(0, [9, round, answer.status, 0]);
        }
    }
    send(0, [2, (nanoseconds() - begin) / ROUNDS, 0, 0]);
    // The supervisor now revokes the access it gave.
    loop {
        sleep(5);
        if call(access, [0; 4]).status == E_CAP {
            send(0, [3, 0, 0, 0]);
            loop {
                sleep(1000);
            }
        }
    }
}

/// Each run tries something else that must fail.
fn intruder(attempt: u64) -> ! {
    if attempt == 0 {
        let forged = call(7, [0; 4]).status; // an empty slot
        let wider = copy(0, 5, 7, 0); // more rights than it was given
        let listen = receive(1).status; // it may write to the console, not read others' output
        let power = system(9, [1, 0, 0, 0, 0, 0]).status;
        let outside = call(u64::MAX, [0; 4]).status;
        let refused = [forged, wider, listen, power, outside]
            .iter()
            .all(|status| *status == E_CAP);
        send(0, [4, refused as u64, 0, 0]);
    }
    unsafe {
        match attempt {
            0 => core::ptr::read_volatile(0x4040_0000 as *const u64), // kernel memory
            1 => core::ptr::read_volatile(0x0900_0000 as *const u64), // a device
            2 => {
                core::ptr::write_volatile(main as *const () as *mut u32, 0);
                0
            } // its own code
            3 => {
                let data = [0xD65F03C0u32; 2];
                core::mem::transmute::<*const u32, extern "C" fn()>(data.as_ptr())();
                0
            }
            4 => {
                asm!("msr ttbr0_el1, xzr");
                0
            } // a privileged register
            _ => overflow(0),
        };
    }
    send(0, [9, attempt, 0, 0]);
    loop {
        sleep(1000);
    }
}

#[inline(never)]
#[allow(unconditional_recursion)]
fn overflow(depth: u64) -> u64 {
    let filler = core::hint::black_box([depth; 64]);
    overflow(depth + 1) + filler[depth as usize % 64]
}

fn hog() -> ! {
    loop {
        core::hint::spin_loop();
    }
}

fn supervisor(devices: u64) -> ! {
    let mut out = Console;
    let names = [
        "read kernel memory",
        "touched a device",
        "rewrote its code",
        "ran its data",
        "used a kernel register",
        "overflowed its stack",
    ];
    let (mut contained, mut finished, mut failed) = (0usize, false, false);
    let mut tested = devices == 0;
    let _ = writeln!(
        out,
        "AETHER microkernel: console driver is running in user mode"
    );
    while !(finished && tested && contained == names.len()) && !failed {
        let message = receive(0);
        let [kind, value, address, _] = message.words;
        match (message.badge, kind) {
            (0xFA17, 4) => {
                let _ = writeln!(
                    out,
                    "ok: stopped a task that {} (reason {value:#x}, address {address:#x})",
                    names[contained]
                );
                contained += 1;
                if contained < names.len() {
                    system(8, [3, 0, 0, 0, 0, 0]);
                }
            }
            (0xFA17, 6..=9) => {
                let name = drivers::NAMES[kind as usize - 6];
                let _ = writeln!(out, "ok: the {name} driver crashed and was restarted");
                system(8, [kind, 0, 0, 0, 0, 0]);
            }
            (10, 5) => tested = true,
            (3, 1) => {
                // The badge tells the server who is calling, and the caller cannot change it.
                copy(2, 5, 1 | 4, 33);
                reply([0; 4], 5 + 1);
            }
            (3, 2) => {
                let _ = writeln!(out, "ok: {ROUNDS} calls to a server, {value} ns each, while a higher-priority task spins forever");
                system(7, [2, 0, 0, 0, 0, 0]);
            }
            (3, 3) => {
                let _ = writeln!(out, "ok: revoked access is gone");
                finished = true;
            }
            (4, 4) if value == 1 => {
                let _ = writeln!(out, "ok: refused forged, widened and missing capabilities");
            }
            (badge, _) => {
                let _ = writeln!(
                    out,
                    "FAIL: unexpected report from {badge}: {:?}",
                    message.words
                );
                failed = true;
            }
        }
    }
    let _ = writeln!(
        out,
        "{}",
        if failed {
            "FAIL"
        } else {
            "PASS: isolation, messaging, revocation, recovery and time budgets"
        }
    );
    system(9, [4, 0, 0, 0, 0, 0]);
    loop {}
}

#[no_mangle]
extern "C" fn main(id: u64, starts: u64, first: u64, second: u64) -> ! {
    match id {
        0 => supervisor(first),
        6 => drivers::disk(first, second),
        7 => drivers::network(first, second),
        8 => drivers::random(first, second),
        9 => drivers::clock(),
        10 => drivers::tester(first),
        1 => console_driver(),
        2 => server(),
        3 => client(),
        4 => intruder(starts),
        _ => hog(),
    }
}

#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    unsafe { asm!("brk #1", options(noreturn)) }
}
