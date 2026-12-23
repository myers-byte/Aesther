//! Everything that touches hardware: page tables, timer, interrupt controller, power.

use core::arch::asm;
use core::ptr::{addr_of, addr_of_mut, read_volatile, write_volatile};

const GICD: usize = 0x0800_0000;
const GICC: usize = 0x0801_0000;
pub const UART: usize = 0x0900_0000;
const TIMER_IRQ: u32 = 30;
pub const TICK_HZ: u64 = 1000;
pub const PAGE: usize = 4096;

pub const USER_BASE: usize = 0x10_0000_0000;
pub const USER_SPAN: usize = 0x20_0000; // one L3 table
pub const STACK_TOP: usize = USER_BASE + USER_SPAN;
pub const DEVICE_VA: usize = USER_BASE + 0x18_0000;
pub const DMA_VA: usize = USER_BASE + 0x1A_0000;
pub const DMA_PAGES: usize = 4;

const VALID: u64 = 1;
const TABLE: u64 = 0b11;
const AF: u64 = 1 << 10;
const SH_INNER: u64 = 0b11 << 8;
const EL0: u64 = 1 << 6;
const READ_ONLY: u64 = 1 << 7;
const NOT_GLOBAL: u64 = 1 << 11;
const PXN: u64 = 1 << 53;
const UXN: u64 = 1 << 54;
const DEVICE: u64 = 1 << 2; // MAIR index 1

#[derive(Clone, Copy, PartialEq)]
pub enum Access {
    ReadExecute,
    ReadWrite,
    Device,
}

#[repr(C, align(4096))]
#[derive(Clone, Copy)]
struct Frame([u64; 512]);

const FRAMES: usize = 1024;
static mut POOL: [Frame; FRAMES] = [Frame([0; 512]); FRAMES];
static mut USED: usize = 0;
static mut KERNEL_L2: Frame = Frame([0; 512]);

/// Hand out a zeroed page. Pages are never returned; restarted tasks reuse their own.
pub fn frame() -> usize {
    unsafe {
        let index = addr_of!(USED).read();
        assert!(index < FRAMES, "out of memory");
        addr_of_mut!(USED).write(index + 1);
        addr_of!(POOL) as usize + index * PAGE
    }
}

pub fn clear(page: usize) {
    unsafe { core::ptr::write_bytes(page as *mut u8, 0, PAGE) }
}

fn entry(table: usize, index: usize) -> *mut u64 {
    assert!(index < 512);
    (table + index * 8) as *mut u64
}

/// The page tables of one task. Kernel mappings are present but closed to user mode.
#[derive(Clone, Copy)]
pub struct Space {
    l1: usize,
    l3: usize,
    asid: u64,
}

impl Space {
    pub const EMPTY: Space = Space {
        l1: 0,
        l3: 0,
        asid: 0,
    };

    pub fn new(asid: u64) -> Space {
        let (l1, l2, l3) = (frame(), frame(), frame());
        unsafe {
            *entry(l1, 0) = DEVICE | AF | PXN | UXN | VALID; // 0..1 GiB: devices, kernel only
            *entry(l1, 1) = addr_of!(KERNEL_L2) as u64 | TABLE;
            *entry(l1, USER_BASE >> 30) = l2 as u64 | TABLE;
            *entry(l2, 0) = l3 as u64 | TABLE;
        }
        Space { l1, l3, asid }
    }

    /// Map one user page. No page can ever be both writable and executable.
    pub fn map(&self, va: usize, page: usize, access: Access) {
        assert!(va >= USER_BASE && va < USER_BASE + USER_SPAN && va % PAGE == 0);
        let rights = match access {
            Access::ReadExecute => READ_ONLY | PXN | SH_INNER,
            Access::ReadWrite => UXN | PXN | SH_INNER,
            Access::Device => UXN | PXN | DEVICE,
        };
        let slot = entry(self.l3, (va - USER_BASE) / PAGE);
        unsafe {
            assert!(*slot == 0, "page mapped twice");
            *slot = page as u64 | rights | AF | EL0 | NOT_GLOBAL | TABLE;
        }
    }

    /// The physical page behind a mapped address, for reloading a restarted task.
    pub fn page(&self, va: usize) -> Option<usize> {
        let value = unsafe { *entry(self.l3, (va - USER_BASE) / PAGE) };
        (value != 0).then_some(value as usize & 0x0000_FFFF_FFFF_F000)
    }

    pub fn activate(&self) {
        unsafe {
            asm!("msr ttbr0_el1, {}", "isb", in(reg) self.l1 as u64 | self.asid << 48);
        }
    }

    pub fn flush(&self) {
        unsafe {
            asm!("dsb ishst", "tlbi aside1is, {}", "ic iallu", "dsb ish", "isb", in(reg) self.asid << 48);
        }
    }
}

/// Turn on the MMU. Kernel code is read-only and kernel data cannot execute.
pub fn start_memory(first: &Space) {
    unsafe {
        let table = addr_of_mut!(KERNEL_L2) as usize;
        for index in 0..512 {
            let rights = if index == 1 {
                READ_ONLY | UXN
            } else {
                UXN | PXN
            };
            *entry(table, index) =
                (0x4000_0000 + index as u64 * 0x20_0000) | rights | SH_INNER | AF | VALID;
        }
        let tcr: u64 = 25 | 1 << 8 | 1 << 10 | 3 << 12 | 1 << 23 | 1 << 32;
        asm!("msr mair_el1, {}", "msr tcr_el1, {}", "isb", in(reg) 0x00FFu64, in(reg) tcr);
        first.activate();
        asm!("dsb ish", "tlbi vmalle1", "dsb ish", "isb");
        let (mut sctlr, features): (u64, u64);
        asm!("mrs {}, sctlr_el1", "mrs {}, id_aa64mmfr1_el1", out(reg) sctlr, out(reg) features);
        sctlr |= 1 | 1 << 2 | 1 << 12 | 1 << 19; // MMU, caches, writable means never executable
        if features >> 20 & 0xF != 0 {
            sctlr &= !(1 << 23); // block kernel access to user pages on every entry, where the CPU can
        }
        asm!("msr sctlr_el1, {}", "isb", in(reg) sctlr);
    }
}

fn reg(address: usize) -> *mut u32 {
    address as *mut u32
}

pub fn start_timer() {
    unsafe {
        write_volatile(reg(GICD), 1);
        write_volatile(reg(GICD + 0x100), 1 << TIMER_IRQ);
        write_volatile(reg(GICC + 4), 0xFF);
        write_volatile(reg(GICC), 1);
        // User mode may read the counter but not program the timer.
        asm!("msr cntkctl_el1, {}", in(reg) 0b10u64);
        rearm();
        asm!("msr cntp_ctl_el0, {}", in(reg) 1u64);
    }
}

fn rearm() {
    unsafe {
        let hz: u64;
        asm!("mrs {}, cntfrq_el0", out(reg) hz);
        asm!("msr cntp_tval_el0, {}", in(reg) hz / TICK_HZ);
    }
}

pub enum Interrupt {
    None,
    Tick,
    Device(usize),
}

/// Acknowledge a pending interrupt. A device's line stays closed until its driver waits again.
pub fn take_interrupt() -> Interrupt {
    unsafe {
        let id = read_volatile(reg(GICC + 0xC));
        let line = id & 0x3FF;
        if line >= 1020 {
            return Interrupt::None;
        }
        let what = if line == TIMER_IRQ {
            rearm();
            Interrupt::Tick
        } else {
            open_line(line as usize, false);
            Interrupt::Device(line as usize)
        };
        write_volatile(reg(GICC + 0x10), id);
        what
    }
}

pub fn open_line(line: usize, open: bool) {
    let set = if open { 0x100 } else { 0x180 };
    unsafe {
        let target = reg(GICD + 0x800 + line / 4 * 4);
        write_volatile(target, read_volatile(target) | 1 << (line % 4 * 8));
        write_volatile(reg(GICD + set + line / 32 * 4), 1 << (line % 32));
        asm!("dsb sy");
    }
}

/// One device found on this board, and the only things its driver will be given.
#[derive(Clone, Copy)]
pub struct Found {
    pub page: usize,
    pub offset: usize,
    pub line: usize,
}

/// Ask the board what is there instead of assuming it. Kinds: 1 network, 2 disk, 4 random numbers.
/// Memory protection works in pages, so a device that shares its page with another is not used.
pub fn find_device(kind: u32) -> Option<Found> {
    const BUS: usize = 0x0A00_0000;
    let look =
        |slot: usize, offset: usize| unsafe { read_volatile(reg(BUS + slot * 0x200 + offset)) };
    let present = |slot: usize| look(slot, 0) == 0x7472_6976 && look(slot, 8) != 0;
    (0..32)
        .find(|&slot| present(slot) && look(slot, 4) == 2 && look(slot, 8) == kind)
        .filter(|&slot| {
            (slot / 8 * 8..slot / 8 * 8 + 8)
                .filter(|&other| present(other))
                .count()
                == 1
        })
        .map(|slot| Found {
            page: BUS + slot / 8 * PAGE,
            offset: slot % 8 * 0x200,
            line: 48 + slot,
        })
}

/// The battery-backed clock, recognised by the maker's number every such part carries.
pub fn find_clock() -> Option<Found> {
    const CLOCK: usize = 0x0901_0000;
    let part = unsafe { read_volatile(reg(CLOCK + 0xFE0)) };
    (part & 0xFF == 0x31).then_some(Found {
        page: CLOCK,
        offset: 0,
        line: 34,
    })
}

pub fn wait_for_interrupt() {
    unsafe { asm!("dsb sy", "wfi") }
}

pub fn power_off() -> ! {
    unsafe {
        asm!("hvc #0", in("x0") 0x8400_0008u64); // PSCI SYSTEM_OFF
    }
    loop {
        wait_for_interrupt();
    }
}

/// Last words only. In normal operation the console belongs to a user-mode driver.
pub struct Emergency;

impl core::fmt::Write for Emergency {
    fn write_str(&mut self, text: &str) -> core::fmt::Result {
        for byte in text.bytes() {
            unsafe { write_volatile(reg(UART), byte as u32) };
        }
        Ok(())
    }
}
