//! The first program in the Linux machine. It fills memory, asks the hypervisor for copies of
//! the whole computer, and proves that they share memory without affecting each other.

#![no_std]
#![no_main]

use core::arch::{asm, global_asm};
use core::fmt::Write;

global_asm!(".global _start", "_start:", "mov x29, xzr", "bl begin");

const BLOCK: usize = 48 << 20;
const COPIES: u64 = 6;

fn call(number: usize, a: usize, b: usize, c: usize, d: usize) -> isize {
    let mut result = a;
    unsafe {
        asm!("svc #0", in("x8") number, inlateout("x0") result, in("x1") b, in("x2") c, in("x3") d,
             in("x4") usize::MAX, in("x5") 0usize)
    };
    result as isize
}

struct Out;
impl Write for Out {
    fn write_str(&mut self, text: &str) -> core::fmt::Result {
        let mut left = text.as_bytes();
        while !left.is_empty() {
            let done = call(64, 1, left.as_ptr() as usize, left.len(), 0);
            if done <= 0 {
                return Err(core::fmt::Error);
            }
            left = &left[done as usize..];
        }
        Ok(())
    }
}

macro_rules! say {
    ($($part:tt)*) => {{ let _ = writeln!(Out, $($part)*); }};
}

fn power_off() -> ! {
    call(29, 1, 0x5409, 1, 0); // wait until everything has been printed
    call(81, 0, 0, 0, 0);
    call(142, 0xfee1dead, 672274793, 0x4321fedc, 0);
    loop {}
}

enum Fork {
    Copy,
    Original(u64),
    Refused,
}

/// Ask for a copy of this whole computer. Both computers return from here.
fn fork() -> Fork {
    let _ = Out.write_str("\x1b]aether;fork\x07");
    let mut line = [0u8; 16];
    let size = call(63, 0, line.as_mut_ptr() as usize, line.len(), 0).max(0) as usize;
    match core::str::from_utf8(&line[..size.min(16)])
        .unwrap_or("")
        .trim()
    {
        "copy" => Fork::Copy,
        other => match other
            .strip_prefix('m')
            .and_then(|number| number.parse().ok())
        {
            Some(number) => Fork::Original(number),
            None => Fork::Refused,
        },
    }
}

fn value(index: usize) -> u64 {
    (index as u64 + 1).wrapping_mul(0x9E37_79B9_7F4A_7C15)
}

/// The number of words that are not what the original wrote.
fn changed(words: &[u64]) -> usize {
    words
        .iter()
        .enumerate()
        .filter(|(index, word)| **word != value(*index))
        .count()
}

#[no_mangle]
extern "C" fn begin() -> ! {
    // Answers from the hypervisor arrive as if typed, so do not repeat them on the screen.
    let mut terminal = [0u32; 16];
    call(29, 0, 0x5401, terminal.as_mut_ptr() as usize, 0);
    terminal[3] &= !0o10;
    call(29, 0, 0x5402, terminal.as_mut_ptr() as usize, 0);

    let mut names = [0u8; 65 * 6];
    call(160, names.as_mut_ptr() as usize, 0, 0, 0);
    let release = core::str::from_utf8(&names[130..195])
        .unwrap_or("?")
        .trim_end_matches('\0');
    let memory = call(222, 0, BLOCK, 3, 0x22);
    if memory < 0 {
        say!("no memory");
        power_off();
    }
    let words = unsafe { core::slice::from_raw_parts_mut(memory as *mut u64, BLOCK / 8) };
    for (index, word) in words.iter_mut().enumerate() {
        *word = value(index);
    }
    say!(
        "Linux {release} is running with {} MiB of data",
        BLOCK >> 20
    );
    for number in 1..=COPIES {
        match fork() {
            Fork::Copy => {
                let before = changed(words);
                let part = (number as usize * 1 << 20) / 8;
                words[part..part + (1 << 20) / 8].fill(number);
                let after = changed(words);
                let good = before == 0 && after == (1 << 20) / 8;
                say!(
                    "copy {number}: {}",
                    if good {
                        "saw the original data and changed 1 MiB"
                    } else {
                        "WRONG DATA"
                    }
                );
                power_off();
            }
            Fork::Original(id) => say!("copy {number} is machine {id}"),
            Fork::Refused => say!("the hypervisor refused a copy"),
        }
    }
    let pause = [2u64, 0];
    call(101, pause.as_ptr() as usize, 0, 0, 0);
    say!(
        "original: {}",
        if changed(words) == 0 {
            "no copy changed my data"
        } else {
            "WRONG DATA"
        }
    );
    power_off()
}

#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    power_off()
}
