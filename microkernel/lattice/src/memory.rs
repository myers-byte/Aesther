//! Guest memory: handed out on first use, and shared between forks until someone writes.

use core::arch::asm;
use core::ptr::{addr_of, addr_of_mut};

pub const PAGE: usize = 4096;
pub const GUEST_RAM: u64 = 0x4000_0000; // where every machine sees its memory
const POOL: usize = 0x6000_0000; // 512 MiB of real memory for all machines
const PAGES: usize = 0x2000_0000 / PAGE;

const VALID: u64 = 0b11;
const AF: u64 = 1 << 10;
const NORMAL: u64 = 0b1111 << 2 | 0b11 << 8;
const DEVICE: u64 = 0b0001 << 2 | NEVER_EXECUTE;
const READ: u64 = 0b01 << 6;
const WRITE: u64 = 0b10 << 6;
const NEVER_EXECUTE: u64 = 1 << 54;
const ADDRESS: u64 = 0x0000_FFFF_FFFF_F000;

/// How many owners each page has. Zero means free.
static mut OWNERS: [u16; PAGES] = [0; PAGES];
static mut NEXT: usize = 0;
static mut IN_USE: usize = 0;

pub fn in_use() -> usize {
    unsafe { addr_of!(IN_USE).read() }
}

fn owners(page: u64) -> &'static mut u16 {
    let index = (page as usize - POOL) / PAGE;
    unsafe { &mut (*addr_of_mut!(OWNERS))[index] }
}

fn take() -> Option<u64> {
    unsafe {
        let next = addr_of_mut!(NEXT);
        for _ in 0..PAGES {
            let index = *next;
            *next = (index + 1) % PAGES;
            if (*addr_of!(OWNERS))[index] == 0 {
                (*addr_of_mut!(OWNERS))[index] = 1;
                *addr_of_mut!(IN_USE) += 1;
                let page = POOL + index * PAGE;
                core::ptr::write_bytes(page as *mut u8, 0, PAGE);
                return Some(page as u64);
            }
        }
    }
    None
}

fn release(page: u64) {
    let count = owners(page);
    *count -= 1;
    if *count == 0 {
        unsafe { *addr_of_mut!(IN_USE) -= 1 };
    }
}

/// Make a page's contents visible to a machine whose own caches are still off.
fn settle(page: u64) {
    for line in (page..page + PAGE as u64).step_by(64) {
        unsafe { asm!("dc civac, {}", in(reg) line) };
    }
    unsafe { asm!("dsb ish", "ic ialluis", "dsb ish", "isb") };
}

fn entries(table: u64) -> &'static mut [u64; 512] {
    unsafe { &mut *(table as *mut [u64; 512]) }
}

/// What one machine can reach. Anything not in here does not exist for it.
#[derive(Clone, Copy)]
pub struct Space {
    root: u64,
    ram: u64, // bytes
    vmid: u64,
    pub pages: u32,
    pub copied: u32,
}

pub enum Fault {
    Handled,
    Outside,
    NoMemory,
}

impl Space {
    pub const EMPTY: Space = Space {
        root: 0,
        ram: 0,
        vmid: 0,
        pages: 0,
        copied: 0,
    };

    pub fn new(vmid: u64, ram: u64) -> Option<Space> {
        Some(Space {
            root: take()?,
            ram,
            vmid,
            pages: 0,
            copied: 0,
        })
    }

    pub fn holds(&self, address: u64) -> bool {
        address >= GUEST_RAM && address - GUEST_RAM < self.ram
    }

    fn slot(&self, address: u64, make: bool) -> Option<&'static mut u64> {
        let mut table = self.root;
        for shift in [30, 21] {
            let entry = &mut entries(table)[(address >> shift) as usize & 511];
            if *entry == 0 {
                if !make {
                    return None;
                }
                *entry = take()? | VALID;
            }
            table = *entry & ADDRESS;
        }
        Some(&mut entries(table)[(address >> 12) as usize & 511])
    }

    /// Give a machine direct use of one page of a device that is safe to hand over.
    pub fn map_device(&self, address: u64, real: u64) {
        *self
            .slot(address, true)
            .expect("no memory for a device map") = real | DEVICE | READ | WRITE | AF | VALID;
    }

    /// Change a live entry safely: take it out, make every core forget it, then put the new one in.
    fn replace(&self, slot: &mut u64, address: u64, value: u64) {
        unsafe {
            core::ptr::write_volatile(slot, 0);
            asm!("dsb ishst", "tlbi ipas2e1is, {}", "dsb ish", "tlbi vmalle1is", "dsb ish", "isb",
                 in(reg) address >> 12);
            core::ptr::write_volatile(slot, value);
            asm!("dsb ishst");
        }
    }

    /// A machine touched a page it does not have, or wrote to one it shares.
    pub fn fault(&mut self, address: u64, writing: bool) -> Fault {
        if !self.holds(address) {
            return Fault::Outside;
        }
        let Some(slot) = self.slot(address, true) else {
            return Fault::NoMemory;
        };
        if *slot == 0 {
            let Some(page) = take() else {
                return Fault::NoMemory;
            };
            settle(page);
            unsafe { core::ptr::write_volatile(slot, page | NORMAL | READ | WRITE | AF | VALID) };
            unsafe { asm!("dsb ishst") };
            self.pages += 1;
        } else if writing && *slot & WRITE == 0 {
            let page = *slot & ADDRESS;
            if *owners(page) == 1 {
                self.replace(slot, address, *slot | WRITE); // the others have gone
                return Fault::Handled;
            }
            let Some(own) = take() else {
                return Fault::NoMemory;
            };
            unsafe { core::ptr::copy_nonoverlapping(page as *const u8, own as *mut u8, PAGE) };
            settle(own);
            self.replace(slot, address, own | NORMAL | READ | WRITE | AF | VALID);
            release(page);
            self.copied += 1;
        }
        Fault::Handled
    }

    /// Copy data in before a machine starts.
    pub fn write(&mut self, address: u64, data: &[u8]) {
        let mut done = 0;
        while done < data.len() {
            let to = address + done as u64;
            if !matches!(self.fault(to, true), Fault::Handled) {
                panic!("a machine's files do not fit in its memory");
            }
            let page = *self.slot(to, false).unwrap() & ADDRESS;
            let offset = to as usize % PAGE;
            let size = (PAGE - offset).min(data.len() - done);
            unsafe {
                core::ptr::copy_nonoverlapping(
                    data[done..].as_ptr(),
                    (page as usize + offset) as *mut u8,
                    size,
                )
            };
            settle(page);
            done += size;
        }
    }

    /// A second machine with the same memory. Only page tables are copied; both sides become
    /// read-only, and the first write to a page gives the writer its own copy.
    pub fn fork(&mut self, vmid: u64) -> Option<Space> {
        let child = Space {
            root: take()?,
            vmid,
            copied: 0,
            ..*self
        };
        for high in 0..4 {
            let middle = entries(self.root)[high];
            if middle == 0 {
                continue;
            }
            let Some(own) = take() else {
                child.erase();
                return None;
            };
            entries(child.root)[high] = own | VALID;
            for (from, to) in entries(middle & ADDRESS).iter().zip(entries(own)) {
                if *from == 0 {
                    continue;
                }
                let Some(leaf) = take() else {
                    child.erase();
                    return None;
                };
                *to = leaf | VALID;
                for (page, copy) in entries(*from & ADDRESS).iter_mut().zip(entries(leaf)) {
                    if *page == 0 {
                        continue;
                    }
                    if *page & NEVER_EXECUTE == 0 {
                        *page &= !WRITE;
                        *owners(*page & ADDRESS) += 1;
                    }
                    *copy = *page;
                }
            }
        }
        self.forget();
        Some(child)
    }

    /// Return everything this machine alone was using.
    pub fn erase(&self) {
        for middle in entries(self.root).iter().filter(|entry| **entry != 0) {
            for leaf in entries(middle & ADDRESS)
                .iter()
                .filter(|entry| **entry != 0)
            {
                for page in entries(leaf & ADDRESS).iter() {
                    if *page != 0 && page & NEVER_EXECUTE == 0 {
                        release(page & ADDRESS);
                    }
                }
                release(leaf & ADDRESS);
            }
            release(middle & ADDRESS);
        }
        release(self.root);
        self.forget();
    }

    pub fn activate(&self) {
        unsafe { asm!("msr vttbr_el2, {}", "isb", in(reg) self.root | self.vmid << 48) };
    }

    /// Drop every cached translation of this machine, whichever machine is running now.
    fn forget(&self) {
        unsafe {
            let running: u64;
            asm!("mrs {}, vttbr_el2", out(reg) running);
            asm!("msr vttbr_el2, {}", "isb", "dsb ishst", "tlbi vmalls12e1is", "dsb ish", "isb",
                 in(reg) self.root | self.vmid << 48);
            asm!("msr vttbr_el2, {}", "isb", in(reg) running);
        }
    }
}

#[repr(C, align(4096))]
struct Table([u64; 512]);
static mut L1: Table = Table([0; 512]);
static mut L2: Table = Table([0; 512]);

/// Turn on the hypervisor's own memory protection: its code cannot change and its data cannot run.
pub fn protect_self() {
    unsafe {
        let (l1, l2) = (addr_of_mut!(L1.0), addr_of_mut!(L2.0));
        const BLOCK: u64 = 0b01 | AF;
        const INNER: u64 = 0b11 << 8;
        (*l1)[0] = BLOCK | 1 << 2 | NEVER_EXECUTE; // devices
        (*l1)[1] = l2 as u64 | VALID;
        for index in 0..512 {
            let rights = if index == 1 { 1 << 7 } else { NEVER_EXECUTE };
            (*l2)[index] = (0x4000_0000 + index as u64 * 0x20_0000) | rights | INNER | BLOCK;
        }
        let own: u64 = 32 | 1 << 8 | 1 << 10 | 3 << 12 | 2 << 16 | 1 << 23 | 1 << 31;
        let guests: u64 = 32 | 1 << 6 | 1 << 8 | 1 << 10 | 3 << 12 | 2 << 16 | 1 << 31;
        asm!("msr mair_el2, {}", "msr tcr_el2, {}", "msr ttbr0_el2, {}", "msr vtcr_el2, {}",
             "dsb ish", "tlbi alle2", "tlbi alle1", "dsb ish", "isb",
             in(reg) 0x00FFu64, in(reg) own, in(reg) l1 as u64, in(reg) guests);
        // MMU, caches, and writable memory can never be executed
        asm!("msr sctlr_el2, {}", "isb", in(reg) 0x30C5_0830u64 | 1 | 1 << 2 | 1 << 12 | 1 << 19);
    }
}
