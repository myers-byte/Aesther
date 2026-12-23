//! The few devices a machine sees. Each is imitated here, except the interrupt acknowledge
//! page, which the processor itself provides separately to every machine.

use core::fmt::Write;
use core::ptr::{read_volatile, write_volatile};

pub const GICD: usize = 0x0800_0000;
pub const GICC: usize = 0x0801_0000;
const GICH: usize = 0x0803_0000;
pub const GICV: usize = 0x0804_0000;
pub const UART: usize = 0x0900_0000;

pub const HOST_TIMER: u32 = 26;
pub const VIRTUAL_TIMER: u32 = 27;
pub const PHYSICAL_TIMER: u32 = 30;
pub const CONSOLE_IRQ: u32 = 33;

pub fn read(address: usize) -> u32 {
    unsafe { read_volatile(address as *const u32) }
}

pub fn write(address: usize, value: u32) {
    unsafe { write_volatile(address as *mut u32, value) }
}

pub fn start_interrupts() {
    write(GICD, 1);
    write(GICD + 0x100, 1 << HOST_TIMER | 1 << VIRTUAL_TIMER);
    write(GICD + 0x104, 1 << (CONSOLE_IRQ - 32));
    write(GICD + 0x820, read(GICD + 0x820) | 1 << 8); // the console interrupt goes to this core
    write(GICC + 4, 0xF0);
    write(GICC, 1);
    write(UART + 0x38, 1 << 4); // tell us about typed characters
    write(GICH, 1);
}

const REGISTERS: usize = 4; // interrupt slots the processor offers a machine
const PENDING: u32 = 1 << 28;
const ACTIVE: u32 = 1 << 29;

/// One machine's interrupt controller.
#[derive(Clone, Copy)]
pub struct Interrupts {
    pending: u64,
    enabled: u64,
    slots: [u32; REGISTERS],
    active_priorities: u32,
    interface: u32,
    on: u32,
}

impl Interrupts {
    pub const NEW: Interrupts = Interrupts {
        pending: 0,
        enabled: 0xFFFF,
        slots: [0; REGISTERS],
        active_priorities: 0,
        interface: 0,
        on: 0,
    };

    pub fn raise(&mut self, irq: u32) {
        self.pending |= 1 << irq;
    }

    /// Something is waiting to be delivered.
    pub fn waiting(&self) -> bool {
        self.on & 1 != 0
            && (self.pending & self.enabled != 0
                || self.slots.iter().any(|slot| slot & PENDING != 0))
    }

    /// Move waiting interrupts into free slots.
    fn fill(&mut self) {
        let mut left = if self.on & 1 != 0 {
            self.pending & self.enabled
        } else {
            0
        };
        while left != 0 {
            let irq = left.trailing_zeros();
            left &= left - 1;
            let known = self
                .slots
                .iter()
                .position(|slot| slot & (PENDING | ACTIVE) != 0 && slot & 0x3FF == irq);
            let place = known.or(self
                .slots
                .iter()
                .position(|slot| slot & (PENDING | ACTIVE) == 0));
            if let Some(place) = place {
                self.slots[place] = match known {
                    Some(_) => self.slots[place] | PENDING,
                    None => PENDING | 0x14 << 23 | irq,
                };
                self.pending &= !(1 << irq);
            }
        }
    }

    pub fn load(&mut self) {
        self.fill();
        for (index, slot) in self.slots.iter().enumerate() {
            write(GICH + 0x100 + index * 4, *slot);
        }
        write(GICH + 0xF0, self.active_priorities);
        write(GICH + 8, self.interface);
    }

    pub fn save(&mut self) {
        for (index, slot) in self.slots.iter_mut().enumerate() {
            *slot = read(GICH + 0x100 + index * 4);
        }
        self.active_priorities = read(GICH + 0xF0);
        self.interface = read(GICH + 8);
    }

    pub fn read(&self, offset: usize) -> u32 {
        let half = |value: u64, base: usize| (value >> ((offset - base) / 4 * 32)) as u32;
        match offset {
            0x000 => self.on,
            0x004 => 1, // 64 interrupts, one core
            0x008 => 0x43B,
            0x100..=0x107 => half(self.enabled, 0x100),
            0x180..=0x187 => half(self.enabled, 0x180),
            0x200..=0x207 => half(self.pending, 0x200),
            0x800..=0x83F => 0x0101_0101,
            0xFE8 => 0x2B,
            _ => 0,
        }
    }

    pub fn write(&mut self, offset: usize, value: u32) {
        let place = |base: usize| (value as u64) << ((offset - base) / 4 * 32);
        match offset {
            0x000 => self.on = value & 1,
            0x100..=0x107 => self.enabled |= place(0x100),
            0x180..=0x187 => {
                self.enabled &= !place(0x180) | 0xFFFF;
                for slot in self.slots.iter_mut() {
                    let irq = *slot & 0x3FF;
                    if *slot & PENDING != 0 && irq < 64 && self.enabled >> irq & 1 == 0 {
                        *slot &= !PENDING;
                        self.pending |= 1 << irq;
                    }
                }
            }
            0x200..=0x207 => self.pending |= place(0x200),
            0x280..=0x287 => self.pending &= !place(0x280),
            0xF00 => self.raise(value & 0xF),
            _ => {}
        }
    }
}

pub struct Out;

impl Write for Out {
    fn write_str(&mut self, text: &str) -> core::fmt::Result {
        for byte in text.bytes() {
            while read(UART + 0x18) & 1 << 5 != 0 {}
            write(UART, byte as u32);
        }
        Ok(())
    }
}

#[macro_export]
macro_rules! say {
    ($($part:tt)*) => {{
        let _ = core::fmt::Write::write_fmt(&mut $crate::devices::Out, format_args!("{}\n", format_args!($($part)*)));
    }};
}

const LINE: usize = 160;
const TYPED: usize = 32;

/// One machine's console. Whole lines are printed with the machine's number in front.
#[derive(Clone, Copy)]
pub struct Console {
    line: [u8; LINE],
    length: usize,
    command: bool,
    typed: [u8; TYPED],
    first: usize,
    count: usize,
    enabled: u32,
    control: [u32; 4],
}

impl Console {
    pub const NEW: Console = Console {
        line: [0; LINE],
        length: 0,
        command: false,
        typed: [0; TYPED],
        first: 0,
        count: 0,
        enabled: 0,
        control: [0; 4],
    };

    pub fn flush(&mut self, id: usize) {
        if self.length > 0 && !self.command {
            let text = core::str::from_utf8(&self.line[..self.length]).unwrap_or("(not text)");
            say!("[{id}] {text}");
        }
        self.length = 0;
    }

    /// True when the machine has asked to be forked, by printing ESC ] aether;fork BEL.
    fn put(&mut self, id: usize, byte: u8) -> bool {
        match byte {
            0x1B => {
                self.flush(id);
                self.command = true;
            }
            7 if self.command => {
                let asked = &self.line[..self.length] == b"]aether;fork";
                self.command = false;
                self.length = 0;
                return asked;
            }
            b'\n' | b'\r' => {
                self.command = false;
                self.flush(id);
            }
            _ => {
                if self.length == LINE {
                    self.command = false;
                    self.flush(id);
                }
                self.line[self.length] = byte;
                self.length += 1;
            }
        }
        false
    }

    pub fn typed(&mut self, text: &[u8]) {
        for byte in text {
            if self.count < TYPED {
                self.typed[(self.first + self.count) % TYPED] = *byte;
                self.count += 1;
            }
        }
    }

    fn status(&self) -> u32 {
        1 << 5 | if self.count > 0 { 1 << 4 | 1 << 6 } else { 0 }
    }

    pub fn interrupts(&self) -> bool {
        self.status() & self.enabled != 0
    }

    pub fn read(&mut self, offset: usize) -> u32 {
        match offset {
            0x00 if self.count > 0 => {
                let byte = self.typed[self.first];
                self.first = (self.first + 1) % TYPED;
                self.count -= 1;
                byte as u32
            }
            0x18 => 1 << 7 | if self.count == 0 { 1 << 4 } else { 0 },
            0x24 | 0x28 | 0x2C | 0x30 => self.control[(offset - 0x24) / 4],
            0x38 => self.enabled,
            0x3C => self.status(),
            0x40 => self.status() & self.enabled,
            0xFE0..=0xFFF => [0x11, 0x10, 0x14, 0x00, 0x0D, 0xF0, 0x05, 0xB1][(offset - 0xFE0) / 4],
            _ => 0,
        }
    }

    pub fn write(&mut self, id: usize, offset: usize, value: u32) -> bool {
        match offset {
            0x00 => return self.put(id, value as u8),
            0x24 | 0x28 | 0x2C | 0x30 => self.control[(offset - 0x24) / 4] = value,
            0x38 => self.enabled = value,
            _ => {}
        }
        false
    }
}
