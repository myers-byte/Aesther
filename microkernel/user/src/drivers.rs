//! Device drivers. Each is an ordinary program that can reach one device and nothing else, so a
//! crash stops one driver and the supervisor starts it again.
//!
//! One limit: this board has no memory guard for devices (IOMMU), so a disk or network driver that
//! turned hostile could tell its device to write anywhere. A crash cannot do that by accident here,
//! because a restarted driver resets its device first.

use crate::{call, nanoseconds, receive, reply, send, sleep, system, Console, DEVICE};
use core::fmt::Write;
use core::ptr::{read_volatile, write_volatile};
use core::sync::atomic::{fence, Ordering};

pub const NAMES: [&str; 4] = ["disk", "network", "random number", "clock"];
pub const DMA: usize = 0x10_001A_0000;
const PAGE: usize = 4096;
pub const QUEUE: u16 = 16;
const CRASH: u64 = 99; // only the test sends this

pub fn load<T: Copy>(address: usize) -> T {
    unsafe { read_volatile(address as *const T) }
}
pub fn store<T: Copy>(address: usize, value: T) {
    unsafe { write_volatile(address as *mut T, value) }
}

pub fn crash() -> ! {
    store(8, 0u64);
    loop {}
}

/// A device that follows the virtio standard, version 1.
pub struct Virtio {
    pub registers: usize,
    memory: u64, // where the device sees the shared memory
    used: [u16; 2],
    size: u16, // how many buffers each queue holds: as many as the device allows, up to QUEUE
}

impl Virtio {
    pub fn start(memory: u64, offset: u64, wanted: u32, queues: usize, least: u16) -> Option<Virtio> {
        let mut device = Virtio {
            registers: DEVICE + offset as usize,
            memory,
            used: [0; 2],
            size: QUEUE,
        };
        device.set(0x70, 0); // reset, which also stops anything a crashed driver had begun
        while device.get(0x70) != 0 {}
        device.set(0x70, 1);
        device.set(0x70, 3);
        device.set(0x14, 0);
        let offered = device.get(0x10);
        device.set(0x24, 0);
        device.set(0x20, offered & wanted);
        device.set(0x24, 1);
        device.set(0x20, 1); // the current standard, not the old draft
        device.set(0x70, 11);
        if device.get(0x70) & 8 == 0 {
            return None;
        }
        for queue in 0..queues {
            let base = memory + (queue * PAGE) as u64;
            device.set(0x30, queue as u32);
            let most = device.get(0x34).min(QUEUE as u32) as u16;
            if most < least {
                return None;
            }
            device.size = device.size.min(1 << most.ilog2());
            for word in (0..PAGE).step_by(8) {
                store(DMA + queue * PAGE + word, 0u64);
            }
            device.set(0x38, device.size as u32);
            for (register, part) in [(0x80, 0), (0x90, 0x100), (0xA0, 0x200)] {
                device.set(register, (base + part) as u32);
                device.set(register + 4, ((base + part) >> 32) as u32);
            }
            device.set(0x44, 1);
        }
        device.set(0x70, 15);
        Some(device)
    }
    fn get(&self, register: usize) -> u32 {
        load(self.registers + register)
    }
    fn set(&self, register: usize, value: u32) {
        store(self.registers + register, value)
    }

    /// Offer a chain of buffers, as (offset in shared memory, size, whether the device writes it).
    pub fn offer(&self, queue: usize, first: u16, parts: &[(usize, u32, bool)]) {
        let base = DMA + queue * PAGE;
        for (index, (offset, size, writes)) in parts.iter().enumerate() {
            let slot = first + index as u16;
            let at = base + slot as usize * 16;
            let more = index + 1 < parts.len();
            store(at, self.memory + *offset as u64);
            store(at + 8, *size);
            store(at + 12, u16::from(more) | u16::from(*writes) << 1);
            store(at + 14, slot + 1);
        }
        let next: u16 = load(base + 0x102);
        store(base + 0x104 + (next % self.size) as usize * 2, first);
        fence(Ordering::SeqCst);
        store(base + 0x102, next.wrapping_add(1));
        fence(Ordering::SeqCst);
        self.set(0x50, queue as u32);
    }

    /// What the device has finished, without waiting.
    pub fn done(&mut self, queue: usize) -> Option<(u16, u32)> {
        let base = DMA + queue * PAGE + 0x200;
        fence(Ordering::SeqCst);
        if load::<u16>(base + 2) == self.used[queue] {
            return None;
        }
        let at = base + 4 + (self.used[queue] % self.size) as usize * 8;
        self.used[queue] = self.used[queue].wrapping_add(1);
        Some((load::<u32>(at) as u16, load(at + 4)))
    }

    /// Tell the device that its interrupt was seen.
    pub fn seen(&self) {
        self.set(0x64, self.get(0x60));
    }

    /// Wait for the device to finish something. Returns which chain and how much was written.
    pub fn finish(&mut self, queue: usize, ticks: u64) -> Option<(u16, u32)> {
        for _ in 0..8 {
            if let Some(found) = self.done(queue) {
                return Some(found);
            }
            let status = system(10, [2, ticks, 0, 0, 0, 0]).status;
            self.seen();
            if status != 0 {
                return None;
            }
        }
        None
    }
}

/// Requests: 1 read 24 bytes, 2 put 16 bytes in the write buffer, 3 write the buffer, 4 size.
pub fn disk(memory: u64, offset: u64) -> ! {
    const REQUEST: usize = 2 * PAGE;
    const READ: usize = 2 * PAGE + 512;
    const WRITE: usize = 2 * PAGE + 1024;
    let Some(mut device) = Virtio::start(memory, offset, 1 << 9, 1, QUEUE) else {
        crash()
    };
    let size: u64 = load(device.registers + 0x100);
    let mut cached = u64::MAX;
    let mut transfer = |kind: u32, sector: u64, buffer: usize| {
        store(DMA + REQUEST, kind);
        store(DMA + REQUEST + 8, sector);
        store(DMA + REQUEST + 16, 0xFFu8);
        let data = (buffer, if kind == 4 { 0 } else { 512 }, kind == 0);
        let (head, tail) = ((REQUEST, 16, false), (REQUEST + 16, 1, true));
        if kind == 4 {
            device.offer(0, 0, &[head, tail]);
        } else {
            device.offer(0, 0, &[head, data, tail]);
        }
        device.finish(0, 1000).is_some() && load::<u8>(DMA + REQUEST + 16) == 0
    };
    loop {
        let [kind, place, a, b] = receive(0).words;
        let answer = match kind {
            1 if place < size && a <= 512 - 24 && a % 8 == 0 => {
                if cached == place || transfer(0, place, READ) {
                    cached = place;
                    let at = DMA + READ + a as usize;
                    [0, load(at), load(at + 8), load(at + 16)]
                } else {
                    cached = u64::MAX;
                    [2, 0, 0, 0]
                }
            }
            2 if place <= 512 - 16 && place % 8 == 0 => {
                store(DMA + WRITE + place as usize, a);
                store(DMA + WRITE + place as usize + 8, b);
                [0; 4]
            }
            3 if place < size => {
                cached = u64::MAX;
                // Then flush, so that success means the data would survive a power cut.
                let done = transfer(1, place, WRITE) && transfer(4, 0, WRITE);
                [if done { 0 } else { 2 }, 0, 0, 0]
            }
            4 => [0, size, 0, 0],
            CRASH => crash(),
            _ => [1, 0, 0, 0],
        };
        reply(answer, 0);
    }
}

fn checksum(bytes: &[u8]) -> u16 {
    let mut sum: u32 = bytes
        .chunks(2)
        .map(|pair| u16::from_be_bytes([pair[0], *pair.get(1).unwrap_or(&0)]) as u32)
        .sum();
    while sum >> 16 != 0 {
        sum = (sum & 0xFFFF) + (sum >> 16);
    }
    !(sum as u16)
}

/// Request 1: send a ping to the gateway and report how long the answer took.
pub fn network(memory: u64, offset: u64) -> ! {
    const ROOM: usize = 1536;
    const HEADER: usize = 12;
    const OUT: usize = 3 * PAGE + 2 * 1024;
    const ME: [u8; 4] = [10, 0, 2, 15];
    const GATEWAY: [u8; 4] = [10, 0, 2, 2];
    let Some(mut device) = Virtio::start(memory, offset, 1 << 5, 2, QUEUE) else {
        crash()
    };
    let mut mac = [0u8; 6];
    for (index, byte) in mac.iter_mut().enumerate() {
        *byte = load(device.registers + 0x100 + index);
    }
    let place = |slot: u16| 2 * PAGE + slot as usize * ROOM;
    for slot in 0..4 {
        device.offer(0, slot, &[(place(slot), ROOM as u32, true)]);
    }
    let mut round = 0u16;
    // Send one frame, then return the first answer that `wanted` accepts.
    let mut ask = |frame: &[u8], wanted: &dyn Fn(&[u8]) -> bool, found: &mut [u8; 64]| -> bool {
        for index in 0..HEADER + frame.len().max(60) {
            let byte = index.checked_sub(HEADER).and_then(|at| frame.get(at));
            store(DMA + OUT + index, *byte.unwrap_or(&0));
        }
        let size = (HEADER + frame.len().max(60)) as u32;
        device.offer(1, 0, &[(OUT, size, false)]);
        if device.finish(1, 1000).is_none() {
            return false;
        }
        for _ in 0..16 {
            let Some((slot, size)) = device.finish(0, 1000) else {
                return false;
            };
            for (index, byte) in found.iter_mut().enumerate() {
                *byte = load(DMA + place(slot % 4) + HEADER + index);
            }
            device.offer(0, slot % 4, &[(place(slot % 4), ROOM as u32, true)]);
            if size as usize >= HEADER + 42 && wanted(found) {
                return true;
            }
        }
        false
    };
    loop {
        let [kind, ..] = receive(0).words;
        let mut found = [0u8; 64];
        let answer = match kind {
            1 => {
                round += 1;
                let mut frame = [0xFFu8; 42]; // to everyone: who has the gateway's address?
                frame[6..12].copy_from_slice(&mac);
                frame[12..22].copy_from_slice(&[8, 6, 0, 1, 8, 0, 6, 4, 0, 1]);
                frame[22..28].copy_from_slice(&mac);
                frame[28..32].copy_from_slice(&ME);
                frame[32..38].fill(0);
                frame[38..42].copy_from_slice(&GATEWAY);
                let is_answer =
                    |got: &[u8]| got[12..14] == [8, 6] && got[21] == 2 && got[28..32] == GATEWAY;
                if ask(&frame, &is_answer, &mut found) {
                    let mut frame = [0u8; 58];
                    frame[..6].copy_from_slice(&found[22..28]);
                    frame[6..12].copy_from_slice(&mac);
                    frame[12..24].copy_from_slice(&[8, 0, 0x45, 0, 0, 44, 0, 0, 0, 0, 64, 1]);
                    frame[26..30].copy_from_slice(&ME);
                    frame[30..34].copy_from_slice(&GATEWAY);
                    let sum = checksum(&frame[14..34]).to_be_bytes();
                    frame[24..26].copy_from_slice(&sum);
                    frame[34] = 8;
                    frame[38..40].copy_from_slice(b"AE");
                    frame[40..42].copy_from_slice(&round.to_be_bytes());
                    frame[42..58].copy_from_slice(b"AETHER says ping");
                    let sum = checksum(&frame[34..]).to_be_bytes();
                    frame[36..38].copy_from_slice(&sum);
                    let is_answer = |got: &[u8]| {
                        got[12..14] == [8, 0]
                            && got[23] == 1
                            && got[26..30] == GATEWAY
                            && got[34] == 0
                            && got[38..58] == frame[38..58]
                            && checksum(&got[34..58]) == 0
                    };
                    let begun = nanoseconds();
                    let good = ask(&frame, &is_answer, &mut found);
                    [if good { 0 } else { 2 }, nanoseconds() - begun, 0, 0]
                } else {
                    [2, 0, 0, 0]
                }
            }
            CRASH => crash(),
            _ => [1, 0, 0, 0],
        };
        reply(answer, 0);
    }
}

/// Request 1: 24 random bytes from the board.
pub fn random(memory: u64, offset: u64) -> ! {
    let Some(mut device) = Virtio::start(memory, offset, 0, 1, 1) else {
        crash()
    };
    loop {
        let [kind, ..] = receive(0).words;
        let answer = match kind {
            1 => {
                device.offer(0, 0, &[(2 * PAGE, 24, true)]);
                match device.finish(0, 1000) {
                    Some((_, 24)) => {
                        let at = DMA + 2 * PAGE;
                        let answer = [0, load(at), load(at + 8), load(at + 16)];
                        (0..3).for_each(|word| store(at + word * 8, 0u64)); // used once
                        answer
                    }
                    _ => [2, 0, 0, 0],
                }
            }
            CRASH => crash(),
            _ => [1, 0, 0, 0],
        };
        reply(answer, 0);
    }
}

/// Requests: 1 the date in seconds since 1970, 2 wait for the clock's own alarm.
pub fn clock() -> ! {
    loop {
        let [kind, seconds, ..] = receive(0).words;
        let answer = match kind {
            1 => [0, load::<u32>(DEVICE) as u64, 0, 0],
            2 if (1..=60).contains(&seconds) => {
                store(DEVICE + 0x1C, 1u32);
                store(DEVICE + 4, load::<u32>(DEVICE) + seconds as u32);
                store(DEVICE + 0x10, 1u32);
                let status = system(10, [2, (seconds + 2) * 1000, 0, 0, 0, 0]).status;
                store(DEVICE + 0x10, 0u32);
                store(DEVICE + 0x1C, 1u32);
                [
                    if status == 0 { 0 } else { 2 },
                    load::<u32>(DEVICE) as u64,
                    0,
                    0,
                ]
            }
            CRASH => crash(),
            _ => [1, 0, 0, 0],
        };
        reply(answer, 0);
    }
}

/// Uses every driver that was found, crashes each one, and uses it again.
pub fn tester(devices: u64) -> ! {
    let mut out = Console;
    let mut check = |good: bool, text: core::fmt::Arguments| {
        let _ = writeln!(out, "{}: {text}", if good { "ok" } else { "FAIL" });
        if !good {
            send(0, [9, 0, 0, 0]);
            loop {
                sleep(1000);
            }
        }
    };
    let pattern = |word: u64| (word + 1).wrapping_mul(0x9E37_79B9_7F4A_7C15);
    for again in [false, true] {
        for index in 0..4u64 {
            let slot = index + 2;
            if devices >> index & 1 == 0 {
                continue;
            }
            if again && call(slot, [CRASH, 0, 0, 0]).status == 0 {
                check(false, format_args!("the driver did not crash"));
            }
            let name = NAMES[index as usize];
            match index {
                0 => {
                    let size = call(slot, [4, 0, 0, 0]).words[1];
                    let label = call(slot, [1, 0, 0, 0]);
                    let bytes = label.words[1].to_le_bytes();
                    let text = core::str::from_utf8(&bytes).unwrap_or("?");
                    check(
                        label.words[0] == 0,
                        format_args!("{name}: {size} sectors, the first begins \"{text}\""),
                    );
                    if !again {
                        for part in 0..32 {
                            call(
                                slot,
                                [2, part * 16, pattern(part * 2), pattern(part * 2 + 1)],
                            );
                        }
                        let done = call(slot, [3, 5, 0, 0]);
                        check(done.words[0] == 0, format_args!("{name}: wrote sector 5"));
                    }
                    let same = (0..62).all(|word| {
                        call(slot, [1, 5, word / 3 * 24, 0]).words[1 + word as usize % 3]
                            == pattern(word)
                    });
                    check(
                        same,
                        format_args!(
                            "{name}: sector 5 holds what was written{}",
                            if again { " before the crash" } else { "" }
                        ),
                    );
                    check(
                        call(slot, [1, size, 0, 0]).words[0] == 1,
                        format_args!("{name}: refused a sector past the end"),
                    );
                }
                1 => {
                    let answer = call(slot, [1, 0, 0, 0]);
                    check(
                        answer.words[0] == 0,
                        format_args!(
                            "{name}: the gateway answered a ping in {} us",
                            answer.words[1] / 1000
                        ),
                    );
                }
                2 => {
                    let (one, two) = (
                        call(slot, [1, 0, 0, 0]).words,
                        call(slot, [1, 0, 0, 0]).words,
                    );
                    check(
                        one[0] == 0 && two[0] == 0 && one != two && one[1] != 0,
                        format_args!("{name}: two different answers from the board"),
                    );
                }
                _ => {
                    let before = call(slot, [1, 0, 0, 0]).words[1];
                    let after = call(slot, [2, 1, 0, 0]);
                    check(
                        after.words[0] == 0 && after.words[1] > before,
                        format_args!("{name}: its alarm rang at {}", after.words[1]),
                    );
                }
            }
        }
    }
    send(0, [5, 0, 0, 0]);
    loop {
        sleep(1000);
    }
}
