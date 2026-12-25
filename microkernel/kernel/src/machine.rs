//! Everything that touches hardware: page tables, timer, interrupt controller, power.

use core::arch::asm;
use core::ptr::{addr_of, addr_of_mut, read_volatile, write_volatile};

const GICD: usize = 0x0800_0000;
const GICC: usize = 0x0801_0000;
pub const UART: usize = 0x0900_0000;
const TIMER_IRQ: u32 = 30;
const NUDGE_IRQ: u32 = 1; // one core asking another to look again
pub const TICK_HZ: u64 = 1000;
pub const PAGE: usize = 4096;

pub const USER_BASE: usize = 0x10_0000_0000;
pub const USER_SPAN: usize = 0x20_0000; // one L3 table: program, devices and stack
pub const HEAP_VA: usize = USER_BASE + 0x100_0000; // grows on request, up to the task's quota
pub const SHARED_VA: usize = USER_BASE + 0x1000_0000; // buffers two tasks both see
pub const STACK_TOP: usize = USER_BASE + USER_SPAN;
pub const DEVICE_VA: usize = USER_BASE + 0x18_0000;
pub const DMA_VA: usize = USER_BASE + 0x1A_0000;
pub const DMA_PAGES: usize = 16;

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
static mut RAM: (usize, usize) = (0, 0); // the rest of the board's memory, once it is known
static mut KERNEL_L2: Frame = Frame([0; 512]);

/// Hand out a zeroed page. Pages are never returned; restarted tasks reuse their own.
pub fn frame() -> usize {
    unsafe {
        let index = addr_of!(USED).read();
        if index < FRAMES {
            addr_of_mut!(USED).write(index + 1);
            return addr_of!(POOL) as usize + index * PAGE;
        }
        let (next, end) = addr_of!(RAM).read();
        assert!(next + PAGE <= end, "out of memory");
        addr_of_mut!(RAM).write((next + PAGE, end));
        clear(next);
        next
    }
}

pub fn free_frames() -> usize {
    unsafe {
        let (next, end) = addr_of!(RAM).read();
        FRAMES - addr_of!(USED).read() + (end - next) / PAGE
    }
}

/// What the board says about itself, from the device tree that QEMU leaves at the start of memory.
pub struct Board {
    pub live: bool, // asked to start the interactive system instead of the self-test
    pub cores: usize,
}

/// Read the few things needed. A missing or odd tree leaves the built-in pool and one core.
pub fn read_board() -> Board {
    const TREE: usize = 0x4000_0000;
    const KERNEL_END: usize = 0x4100_0000;
    let mut board = Board { live: false, cores: 1 };
    let word = |at: usize| u32::from_be(unsafe { read_volatile((TREE + at) as *const u32) }) as usize;
    let size = word(4);
    if word(0) != 0xD00D_FEED || !(40..0x20_0000).contains(&size) {
        return board;
    }
    let (mut at, texts, end) = (word(8), word(12), word(8) + word(36));
    let bytes = |at: usize, count: usize| unsafe {
        core::slice::from_raw_parts((TREE + at) as *const u8, count)
    };
    let name_at = |at: usize| -> &[u8] {
        let mut count = 0;
        while at + count < size && bytes(at + count, 1)[0] != 0 {
            count += 1;
        }
        bytes(at, count)
    };
    let (mut node, mut cores): (&[u8], usize) = (b"", 0);
    while at + 4 <= end && end <= size {
        let token = word(at);
        at += 4;
        match token {
            1 => {
                node = name_at(at);
                at += (node.len() + 4) & !3;
                cores += usize::from(node.starts_with(b"cpu@"));
            }
            3 => {
                let (count, name) = (word(at), name_at(texts + word(at + 4)));
                at += 8;
                if at + count > size {
                    break;
                }
                if node.starts_with(b"memory@") && name == b"reg" && count >= 16 {
                    let top = (word(at + 4) + (word(at + 8) << 32) + word(at + 12)).min(0x8000_0000);
                    if top > KERNEL_END {
                        unsafe { addr_of_mut!(RAM).write((KERNEL_END, top)) };
                    }
                } else if node == b"chosen" && name == b"bootargs" {
                    board.live = bytes(at, count).starts_with(b"live");
                }
                at += (count + 3) & !3;
            }
            2 | 4 => {}
            _ => break,
        }
    }
    board.cores = cores.clamp(1, crate::CORES);
    board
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
    l2: usize,
    asid: u64,
}

impl Space {
    pub const EMPTY: Space = Space {
        l1: 0,
        l2: 0,
        asid: 0,
    };

    pub fn new(asid: u64) -> Space {
        let (l1, l2) = (frame(), frame());
        unsafe {
            *entry(l1, 0) = DEVICE | AF | PXN | UXN | VALID; // 0..1 GiB: devices, kernel only
            *entry(l1, 1) = addr_of!(KERNEL_L2) as u64 | TABLE;
            *entry(l1, USER_BASE >> 30) = l2 as u64 | TABLE;
        }
        Space { l1, l2, asid }
    }

    /// The table entry for a user address, making its last-level table if asked to.
    fn slot(&self, va: usize, make: bool) -> Option<*mut u64> {
        assert!(va >= USER_BASE && va < USER_BASE + (1 << 30) && va % PAGE == 0);
        let above = entry(self.l2, (va - USER_BASE) >> 21);
        unsafe {
            if *above == 0 {
                if !make {
                    return None;
                }
                *above = frame() as u64 | TABLE;
            }
            let table = *above as usize & 0x0000_FFFF_FFFF_F000;
            Some(entry(table, va / PAGE % 512))
        }
    }

    /// Map one user page. No page can ever be both writable and executable.
    pub fn map(&self, va: usize, page: usize, access: Access) {
        let rights = match access {
            Access::ReadExecute => READ_ONLY | PXN | SH_INNER,
            Access::ReadWrite => UXN | PXN | SH_INNER,
            Access::Device => UXN | PXN | DEVICE,
        };
        let slot = self.slot(va, true).unwrap();
        unsafe {
            assert!(*slot == 0, "page mapped twice");
            *slot = page as u64 | rights | AF | EL0 | NOT_GLOBAL | TABLE;
            asm!("dsb ishst", "isb");
        }
    }

    /// The physical page behind a mapped address, for reloading a restarted task.
    pub fn page(&self, va: usize) -> Option<usize> {
        let value = unsafe { *self.slot(va, false)? };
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
            let rights = if index == 1 || index == 2 {
                READ_ONLY | UXN
            } else {
                UXN | PXN
            };
            *entry(table, index) =
                (0x4000_0000 + index as u64 * 0x20_0000) | rights | SH_INNER | AF | VALID;
        }
    }
    enable_memory(first);
}

/// Each core turns on the same map for itself.
pub fn enable_memory(first: &Space) {
    unsafe {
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
        write_volatile(reg(GICD + 0x100), 1 << TIMER_IRQ | 1 << NUDGE_IRQ);
        write_volatile(reg(GICC + 4), 0xFF);
        write_volatile(reg(GICC), 1);
        // User mode may read the counter but not program the timer.
        asm!("msr cntkctl_el1, {}", in(reg) 0b10u64);
    }
    wake_in(1);
}

fn counts_per_tick() -> u64 {
    let hz: u64;
    unsafe { asm!("mrs {}, cntfrq_el0", out(reg) hz) };
    hz / TICK_HZ
}

/// Ticks since the board was turned on.
pub fn ticks() -> u64 {
    let count: u64;
    unsafe { asm!("isb", "mrs {}, cntpct_el0", out(reg) count) };
    count / counts_per_tick()
}

/// This core's next timer interrupt, when that tick begins.
pub fn wake_in(ticks_from_now: u64) {
    let at = (ticks() + ticks_from_now) * counts_per_tick();
    unsafe { asm!("msr cntp_cval_el0, {}", "msr cntp_ctl_el0, {}", "isb", in(reg) at, in(reg) 1u64) };
}

pub fn no_alarm() {
    unsafe { asm!("msr cntp_ctl_el0, xzr", "isb") };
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
        let what = if line == NUDGE_IRQ {
            Interrupt::None
        } else if line == TIMER_IRQ {
            wake_in(1);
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

pub fn core() -> usize {
    let id: usize;
    unsafe { asm!("mrs {}, mpidr_el1", out(reg) id) };
    id & 0xFF
}

/// Ask the firmware to start another core at `secondary`, with its own stack.
pub fn start_core(id: usize, stack: usize) -> bool {
    extern "C" {
        fn secondary();
    }
    let status: i64;
    unsafe {
        asm!("dsb sy", "hvc #0", inlateout("x0") 0xC400_0003u64 => status, in("x1") id,
            in("x2") secondary as *const () as usize, in("x3") stack, clobber_abi("C"));
    }
    status == 0
}

pub fn nudge(core: usize) {
    unsafe {
        asm!("dsb ish");
        write_volatile(reg(GICD + 0xF00), 1 << (16 + core) | NUDGE_IRQ);
    }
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
