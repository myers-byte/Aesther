//! The serial line. Prints for everyone; keeps what is typed until someone asks for it.

use crate::drivers::{load, store};
use crate::*;

const DATA: usize = DEVICE;
const FLAGS: usize = DEVICE + 0x18;
pub const TAKE: u64 = 0x100; // ask for typed bytes instead of printing
pub const STOP: u64 = 1; // the signal for Ctrl-C

pub fn run() -> ! {
    let (mut typed, mut first, mut count) = ([0u8; 1024], 0usize, 0usize);
    store(DEVICE + 0x2C, 0x70u32); // eight bits, with the device's own buffer
    store(DEVICE + 0x38, 1u32 << 4 | 1 << 6); // tell us when something was typed
    system(13, [2, 0, 1, 0, 0, 0]);
    loop {
        let message = receive(0);
        if message.badge == SIGNAL {
            // Say so first, then read: a key that arrives in between is read now or signals again. The other way
            // round it would be acknowledged unread, and the line would stay silent for ever.
            store(DEVICE + 0x44, 1u32 << 4 | 1 << 6);
            while load::<u32>(FLAGS) & 1 << 4 == 0 {
                let byte = load::<u32>(DATA) as u8;
                if byte == 3 {
                    system(12, [7, STOP, 0, 0, 0, 0]);
                    count = 0; // what was typed before is not meant any more
                }
                if count < typed.len() {
                    typed[(first + count) % typed.len()] = byte;
                    count += 1;
                }
            }
            system(13, [2, 0, 1, 0, 0, 0]);
        } else if message.words[0] == TAKE {
            let mut part = [0u8; 24];
            let size = count.min(message.words[1].clamp(1, 24) as usize);
            for byte in part.iter_mut().take(size) {
                *byte = typed[first];
                first = (first + 1) % typed.len();
                count -= 1;
            }
            reply(pack(&part[..size]), 0);
        } else {
            for index in 0..message.words[0].min(24) as usize {
                let byte = (message.words[1 + index / 8] >> (index % 8 * 8)) as u8;
                while load::<u32>(FLAGS) & 1 << 5 != 0 {}
                store(DATA, byte as u32);
            }
            reply([0; 4], 0);
        }
    }
}

/// The next typed byte, waiting for it.
pub fn byte() -> u8 {
    let mut quiet = 0u64;
    loop {
        let found = call(1, [TAKE, 1, 0, 0]).words;
        if found[0] == 1 {
            return found[1] as u8;
        }
        sleep((4 + quiet / 16).min(40)); // the longer nothing is typed, the more seldom it asks
        quiet += 1;
    }
}
