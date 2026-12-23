//! Lattice: a small hypervisor for ARM64 that can fork a running machine.
//!
//! It runs below every operating system, at EL2, and keeps machines apart with the
//! processor's second level of address translation. Full Linux, the AETHER microkernel and
//! bare programs run side by side. A machine that is allowed to can ask for a copy of itself:
//! the copy starts at the same instruction with the same memory, and pages are duplicated only
//! when one side writes to them.

#![no_std]
#![no_main]

mod devices;
mod memory;

use core::arch::{asm, global_asm};
use core::ptr::addr_of_mut;
use devices::{Console, Interrupts, CONSOLE_IRQ, HOST_TIMER, PHYSICAL_TIMER, VIRTUAL_TIMER};
use memory::{Fault, Space, GUEST_RAM};

global_asm!(include_str!("boot.s"));

static MICROKERNEL: &[u8] = include_bytes!(env!("AETHER_MK_KERNEL"));
static LINUX_TREE: &[u8] = include_bytes!(env!("AETHER_LATTICE_DTB"));
const BUNDLE: usize = 0x4800_0000; // Linux and its RAM disk, placed here by the loader
const MACHINES: usize = 16;
const SLICE_US: u64 = 5000;

#[repr(C)]
#[derive(Clone, Copy)]
struct Registers {
    x: [u64; 31],
    pc: u64,
    state: u64,
}

#[repr(C, align(16))]
#[derive(Clone, Copy)]
struct Vectors([u64; 66]);

extern "C" {
    fn save_vectors(to: *mut Vectors);
    fn load_vectors(from: *const Vectors);
}

macro_rules! system_registers {
    ($($name:literal),*) => {
        const SYSTEM: usize = [$($name),*].len();
        fn save_system(to: &mut [u64; SYSTEM]) {
            let mut slot = to.iter_mut();
            $(unsafe { asm!(concat!("mrs {}, ", $name), out(reg) *slot.next().unwrap()) };)*
        }
        fn load_system(from: &[u64; SYSTEM]) {
            let mut slot = from.iter();
            $(unsafe { asm!(concat!("msr ", $name, ", {}"), in(reg) *slot.next().unwrap()) };)*
            unsafe { asm!("isb") };
        }
    };
}
// sctlr_el1 must stay first: a new machine starts with only that one set.
system_registers!(
    "sctlr_el1",
    "ttbr0_el1",
    "ttbr1_el1",
    "tcr_el1",
    "mair_el1",
    "amair_el1",
    "vbar_el1",
    "esr_el1",
    "far_el1",
    "afsr0_el1",
    "afsr1_el1",
    "contextidr_el1",
    "tpidr_el0",
    "tpidrro_el0",
    "tpidr_el1",
    "cpacr_el1",
    "elr_el1",
    "spsr_el1",
    "sp_el0",
    "sp_el1",
    "par_el1",
    "cntkctl_el1",
    "csselr_el1",
    "cntv_cval_el0"
);

/// An address, shown the usual way.
#[derive(Clone, Copy, PartialEq)]
struct Place(u64);
impl core::fmt::Debug for Place {
    fn fmt(&self, to: &mut core::fmt::Formatter) -> core::fmt::Result {
        write!(to, "{:#x}", self.0)
    }
}

#[derive(Clone, Copy, PartialEq, Debug)]
enum End {
    TurnedOff,
    Restarted,
    ReachedOutside(Place),
    OutOfMemory,
    Illegal(Place),
    Stopped,
}

#[derive(Clone, Copy, PartialEq)]
enum State {
    Free,
    Ready,
    Waiting,
    Ended(End),
}

#[derive(Clone, Copy)]
struct Timer {
    control: u64,
    deadline: u64,
    fired: bool,
}

impl Timer {
    const OFF: Timer = Timer {
        control: 0,
        deadline: 0,
        fired: false,
    };
    fn next(&self) -> u64 {
        if self.control & 3 == 1 && !self.fired {
            self.deadline
        } else {
            u64::MAX
        }
    }
}

#[derive(Clone, Copy)]
struct Machine {
    registers: Registers, // first, so its address is the machine's address
    vectors: Vectors,
    system: [u64; SYSTEM],
    space: Space,
    interrupts: Interrupts,
    console: Console,
    virtual_timer: u64, // control bits; the deadline is among the system registers
    physical_timer: Timer,
    state: State,
    name: &'static str,
    may_fork: bool,
    background: bool, // does not keep the hypervisor running
    expected: fn(End) -> bool,
}

const NOBODY: usize = usize::MAX;
const FREE: Machine = Machine {
    registers: Registers {
        x: [0; 31],
        pc: 0,
        state: 0,
    },
    vectors: Vectors([0; 66]),
    system: [0; SYSTEM],
    space: Space::EMPTY,
    interrupts: Interrupts::NEW,
    console: Console::NEW,
    virtual_timer: 0,
    physical_timer: Timer::OFF,
    state: State::Free,
    name: "",
    may_fork: false,
    background: false,
    expected: |_| false,
};

struct Lattice {
    machines: [Machine; MACHINES],
    current: usize,
    slice_ends: u64,
    ticks_per_us: u64,
    forks: u32,
    slowest_fork_us: u64,
    surprises: u32,
}

static mut LATTICE: Lattice = Lattice {
    machines: [FREE; MACHINES],
    current: NOBODY,
    slice_ends: 0,
    ticks_per_us: 1,
    forks: 0,
    slowest_fork_us: 0,
    surprises: 0,
};

/// One core, and interrupts stay masked at this level, so this reference is always unique.
fn lattice() -> &'static mut Lattice {
    unsafe { &mut *addr_of_mut!(LATTICE) }
}

fn now() -> u64 {
    let value: u64;
    unsafe { asm!("isb", "mrs {}, cntpct_el0", out(reg) value) };
    value
}

fn firmware(function: u64) -> ! {
    unsafe { asm!("smc #0", in("x0") function) };
    loop {
        unsafe { asm!("wfi") };
    }
}

const POWER_OFF: u64 = 0x8400_0008;

/// Processor features as a machine sees them. Only those kept apart between machines are shown;
/// anything unknown reads as "not present", so a newer processor cannot open a gap.
fn feature(group: u64, operation: u64) -> u64 {
    macro_rules! real {
        ($name:literal) => {{
            let value: u64;
            unsafe { asm!(concat!("mrs {}, ", $name), out(reg) value) };
            value
        }};
    }
    match (group, operation) {
        (4, 0) => real!("id_aa64pfr0_el1") & 0x00FF_0000 | 0x11, // floating point; 64-bit user and kernel
        (5, 0) => 0x10_1006,                                     // the smallest debug unit allowed
        (6, 0) => real!("id_aa64isar0_el1") & !(0xF << 24),
        (6, 1) => real!("id_aa64isar1_el1") & 0x00F0_000F,
        (7, 0) => real!("id_aa64mmfr0_el1") & 0xFFFF_FFFF,
        (7, 1) => real!("id_aa64mmfr1_el1") & 0x00F0_F00F, // no nested hypervisor
        _ => 0,
    }
}

impl Lattice {
    fn create(
        &mut self,
        name: &'static str,
        megabytes: u64,
        expected: fn(End) -> bool,
    ) -> &mut Machine {
        let id = self.free().expect("no room for another machine");
        let machine = &mut self.machines[id];
        *machine = FREE;
        machine.name = name;
        machine.expected = expected;
        machine.space =
            Space::new(id as u64 + 1, megabytes << 20).expect("no memory for a machine");
        machine.system[0] = 0x30C5_0838; // address translation off, as after a reset
        machine.registers.state = 0x3C5; // kernel level, interrupts masked
        for page in 0..2 {
            machine.space.map_device(
                (devices::GICC + page * 4096) as u64,
                (devices::GICV + page * 4096) as u64,
            );
        }
        machine.state = State::Ready;
        machine
    }

    fn free(&self) -> Option<usize> {
        let find = |wanted: fn(State) -> bool| {
            self.machines
                .iter()
                .position(|machine| wanted(machine.state))
        };
        find(|state| state == State::Free).or(find(|state| matches!(state, State::Ended(_))))
    }

    // --- switching ---------------------------------------------------------

    fn leave(&mut self) {
        if self.current == NOBODY {
            return;
        }
        let machine = &mut self.machines[self.current];
        save_system(&mut machine.system);
        unsafe {
            asm!("mrs {}, cntv_ctl_el0", out(reg) machine.virtual_timer);
            asm!("msr cntv_ctl_el0, xzr", "isb");
            save_vectors(&mut machine.vectors);
        }
        self.current = NOBODY;
    }

    fn enter(&mut self, id: usize) {
        let machine = &mut self.machines[id];
        machine.space.activate();
        load_system(&machine.system);
        unsafe {
            asm!("msr cntv_ctl_el0, {}", "isb", in(reg) machine.virtual_timer & 3);
            load_vectors(&machine.vectors);
        }
        self.current = id;
        self.slice_ends = now() + SLICE_US * self.ticks_per_us;
    }

    /// Wake machines whose timers have run out. Returns when the next one will.
    fn timers(&mut self) -> u64 {
        let (time, current) = (now(), self.current);
        let mut next = u64::MAX;
        for (id, machine) in self.machines.iter_mut().enumerate() {
            if !matches!(machine.state, State::Ready | State::Waiting) {
                continue;
            }
            if machine.physical_timer.next() <= time {
                machine.physical_timer.fired = true;
                machine.interrupts.raise(PHYSICAL_TIMER);
            }
            // The running machine's virtual timer is in the processor, which interrupts by itself.
            if id != current && machine.virtual_timer & 3 == 1 {
                let deadline = machine.system[SYSTEM - 1];
                if deadline <= time {
                    machine.virtual_timer |= 2;
                    machine.interrupts.raise(VIRTUAL_TIMER);
                } else {
                    next = next.min(deadline);
                }
            }
            next = next.min(machine.physical_timer.next());
            if machine.state == State::Waiting && machine.interrupts.waiting() {
                machine.state = State::Ready;
            }
        }
        next
    }

    /// Choose who runs next, sleeping while nobody can.
    fn resume(&mut self) -> *mut Registers {
        loop {
            let next = self.timers();
            let time = now();
            let running =
                self.current != NOBODY && self.machines[self.current].state == State::Ready;
            if !running || time >= self.slice_ends {
                let from = if self.current == NOBODY {
                    0
                } else {
                    self.current + 1
                };
                let choice = (0..MACHINES)
                    .map(|step| (from + step) % MACHINES)
                    .find(|&id| self.machines[id].state == State::Ready);
                match choice {
                    Some(id) if id == self.current => {
                        self.slice_ends = time + SLICE_US * self.ticks_per_us
                    }
                    Some(id) => {
                        self.leave();
                        self.enter(id);
                    }
                    None => {
                        self.leave();
                        if self.finished() {
                            self.report();
                        }
                        alarm(next);
                        unsafe { asm!("dsb sy", "wfi") };
                        self.interrupt();
                        continue;
                    }
                }
            }
            if self.finished() {
                self.leave();
                self.report();
            }
            alarm(next.min(self.slice_ends));
            let machine = &mut self.machines[self.current];
            machine.interrupts.load();
            return &mut machine.registers;
        }
    }

    // --- ends --------------------------------------------------------------

    fn finished(&self) -> bool {
        !self.machines.iter().any(|machine| {
            !machine.background && matches!(machine.state, State::Ready | State::Waiting)
        })
    }

    fn end(&mut self, id: usize, how: End) {
        let machine = &mut self.machines[id];
        machine.console.flush(id);
        machine.space.erase();
        machine.state = State::Ended(how);
        let as_planned = (machine.expected)(how);
        self.surprises += u32::from(!as_planned);
        say!(
            "lattice: machine {id} ({}) ended: {how:?}; {} pages used, {} copied{}",
            machine.name,
            machine.space.pages,
            machine.space.copied,
            if as_planned { "" } else { " - NOT EXPECTED" }
        );
    }

    fn report(&mut self) -> ! {
        for id in 0..MACHINES {
            if matches!(self.machines[id].state, State::Ready | State::Waiting) {
                self.end(id, End::Stopped);
            }
        }
        let left = memory::in_use();
        say!(
            "lattice: {} forks, slowest {} us; {left} pages still in use",
            self.forks,
            self.slowest_fork_us
        );
        let good = self.surprises == 0 && left == 0;
        say!(
            "{}",
            if good {
                "PASS: lattice"
            } else {
                "FAIL: lattice"
            }
        );
        firmware(POWER_OFF)
    }

    // --- the fork ----------------------------------------------------------

    /// Copy the running machine. Both continue from here; each is told who it is on its console.
    fn fork(&mut self) {
        let parent = self.current;
        let begun = now();
        let (Some(id), true) = (self.free(), self.machines[parent].may_fork) else {
            return self.machines[parent].console.typed(b"no\n");
        };
        let machine = &mut self.machines[parent];
        save_system(&mut machine.system);
        unsafe {
            asm!("mrs {}, cntv_ctl_el0", out(reg) machine.virtual_timer);
            save_vectors(&mut machine.vectors);
        }
        let Some(space) = machine.space.fork(id as u64 + 1) else {
            return machine.console.typed(b"no\n");
        };
        self.machines[id] = Machine {
            space,
            ..self.machines[parent]
        };
        let spent = (now() - begun) / self.ticks_per_us;
        self.forks += 1;
        self.slowest_fork_us = self.slowest_fork_us.max(spent);
        say!(
            "lattice: machine {parent} forked into {id} in {spent} us, sharing {} pages",
            space.pages
        );
        self.machines[id].console.typed(b"copy\n");
        let digits = [b'm', b'0' + (id / 10) as u8, b'0' + (id % 10) as u8, b'\n'];
        self.machines[parent].console.typed(&digits);
        for one in [id, parent] {
            if self.machines[one].console.interrupts() {
                self.machines[one].interrupts.raise(CONSOLE_IRQ);
            }
        }
    }

    // --- what machines do ----------------------------------------------------

    /// A real interrupt. Machines never see these directly.
    fn interrupt(&mut self) {
        let id = devices::read(devices::GICC + 0xC);
        match id & 0x3FF {
            HOST_TIMER => unsafe { asm!("msr cnthp_ctl_el2, xzr", "isb") },
            VIRTUAL_TIMER if self.current != NOBODY => {
                // Quiet the timer until the machine sets it again, then pass the interrupt on.
                unsafe {
                    let control: u64;
                    asm!("mrs {}, cntv_ctl_el0", out(reg) control);
                    asm!("msr cntv_ctl_el0, {}", "isb", in(reg) control & 3 | 2);
                }
                self.machines[self.current].interrupts.raise(VIRTUAL_TIMER);
            }
            CONSOLE_IRQ => {
                while devices::read(devices::UART + 0x18) & 1 << 4 == 0 {
                    let byte = [devices::read(devices::UART) as u8];
                    // Typing goes to the first machine that listens.
                    if let Some(machine) = self.machines.iter_mut().find(|machine| {
                        machine.may_fork && matches!(machine.state, State::Ready | State::Waiting)
                    }) {
                        machine.console.typed(&byte);
                        machine.interrupts.raise(CONSOLE_IRQ);
                    }
                }
            }
            1020.. => return,
            _ => {}
        }
        devices::write(devices::GICC + 0x10, id);
    }

    fn exit(&mut self, reason: u64, address: u64, page: u64) {
        let id = self.current;
        let machine = &mut self.machines[id];
        match reason >> 26 {
            0x01 => {
                machine.registers.pc += 4; // waiting for an interrupt
                if !machine.interrupts.waiting() {
                    machine.state = State::Waiting;
                }
            }
            0x16 => self.request(),
            0x17 => {
                machine.registers.pc += 4; // no machine may talk to the real firmware
                machine.registers.x[0] = u64::MAX;
            }
            0x18 => self.system_register(reason),
            0x20 | 0x24 => {
                let place = (page >> 4) << 12 | address & 0xFFF;
                let instruction = reason >> 26 == 0x20;
                let device = place & !0xFFF;
                if !instruction
                    && (device == devices::GICD as u64 || device == devices::UART as u64)
                {
                    return self.device(reason, place);
                }
                if !instruction && (0x0901_0000..0x0A00_4000).contains(&place) {
                    return self.nothing_there(reason);
                }
                let writing = !instruction && (reason >> 6 & 1 != 0 || reason & 0x3C == 0xC);
                match machine.space.fault(place, writing) {
                    Fault::Handled => {}
                    Fault::Outside => self.end(id, End::ReachedOutside(Place(place))),
                    Fault::NoMemory => self.end(id, End::OutOfMemory),
                }
            }
            other => self.end(id, End::Illegal(Place(other))),
        }
    }

    /// Power management calls, as every ARM system makes them.
    fn request(&mut self) {
        let id = self.current;
        let x = &mut self.machines[id].registers.x;
        match x[0] as u32 as u64 {
            0x8400_0000 => x[0] = 0x1_0001,
            0x8400_0006 => x[0] = 2,
            POWER_OFF => self.end(id, End::TurnedOff),
            0x8400_0009 => self.end(id, End::Restarted),
            0x8400_000A if x[1] == 0x8400_0000 || x[1] == POWER_OFF => x[0] = 0,
            _ => x[0] = u64::MAX,
        }
    }

    fn system_register(&mut self, reason: u64) {
        let machine = &mut self.machines[self.current];
        machine.registers.pc += 4;
        let (reading, register) = (reason & 1 != 0, (reason >> 5 & 31) as usize);
        let value = if register == 31 {
            0
        } else {
            machine.registers.x[register]
        };
        let timer = &mut machine.physical_timer;
        let time = now();
        // op0, op1, CRn, CRm, op2
        let which = (
            reason >> 20 & 3,
            reason >> 14 & 7,
            reason >> 10 & 15,
            reason >> 1 & 15,
            reason >> 17 & 7,
        );
        let answer = match which {
            (3, 3, 14, 2, operation @ 0..=2) => {
                if !reading {
                    match operation {
                        0 => timer.deadline = time.wrapping_add(value as i32 as i64 as u64),
                        1 => timer.control = value & 3,
                        _ => timer.deadline = value,
                    }
                    timer.fired = false;
                }
                match operation {
                    0 => timer.deadline.wrapping_sub(time) & 0xFFFF_FFFF,
                    1 => {
                        timer.control
                            | u64::from(timer.control & 1 != 0 && timer.deadline <= time) << 2
                    }
                    _ => timer.deadline,
                }
            }
            (3, 0, 0, group @ 1..=7, operation) => feature(group, operation),
            (2, ..) | (3, _, 9, ..) | (3, 3, 14, 8..=15, _) => 0, // debug and counters: present but empty
            _ => return self.end(self.current, End::Illegal(Place(reason))),
        };
        if reading && register != 31 {
            machine.registers.x[register] = answer;
        }
    }

    /// Where a board might have a clock or a disk. Reading zero is how a system learns there is none.
    fn nothing_there(&mut self, reason: u64) {
        let machine = &mut self.machines[self.current];
        machine.registers.pc += 4;
        let register = (reason >> 16 & 31) as usize;
        if reason & (1 << 24 | 1 << 6) == 1 << 24 && register != 31 {
            machine.registers.x[register] = 0;
        }
    }

    fn device(&mut self, reason: u64, place: u64) {
        let id = self.current;
        if reason & 1 << 24 == 0 {
            return self.end(id, End::Illegal(Place(reason)));
        }
        let machine = &mut self.machines[id];
        machine.registers.pc += 4;
        let (register, writing) = ((reason >> 16 & 31) as usize, reason & 1 << 6 != 0);
        let value = if register == 31 {
            0
        } else {
            machine.registers.x[register]
        } as u32;
        let (offset, console) = (place as usize & 0xFFC, place >= devices::UART as u64);
        let shift = (place & 3) * 8;
        if writing {
            let value = value << shift;
            if !console {
                machine.interrupts.write(offset, value);
            } else if machine.console.write(id, offset, value) {
                return self.fork();
            }
        } else {
            let found = if console {
                machine.console.read(offset)
            } else {
                machine.interrupts.read(offset)
            };
            let size = 8 << (reason >> 22 & 3);
            let mask = if size >= 32 {
                u32::MAX
            } else {
                (1 << size) - 1
            };
            if register != 31 {
                machine.registers.x[register] = (found >> shift & mask) as u64;
            }
        }
        if console && machine.console.interrupts() {
            machine.interrupts.raise(CONSOLE_IRQ);
        }
    }

    // --- the machines ----------------------------------------------------------

    /// Load the microkernel, unchanged, exactly as a bootloader would.
    fn add_microkernel(&mut self) {
        let machine = self.create("microkernel", 64, |end| end == End::TurnedOff);
        let word = |at: usize, size: usize| {
            MICROKERNEL[at..at + size]
                .iter()
                .rev()
                .fold(0usize, |value, byte| value << 8 | *byte as usize)
        };
        for index in 0..word(56, 2) {
            let header = word(32, 8) + index * word(54, 2);
            if word(header, 4) == 1 {
                let (offset, size) = (word(header + 8, 8), word(header + 32, 8));
                machine.space.write(
                    word(header + 24, 8) as u64,
                    &MICROKERNEL[offset..offset + size],
                );
            }
        }
        machine.registers.pc = word(24, 8) as u64;
    }

    fn add_linux(&mut self) -> bool {
        let field = |index: usize| unsafe { ((BUNDLE + index * 8) as *const u64).read_volatile() };
        if field(0) != u64::from_le_bytes(*b"LATTICE1") {
            return false;
        }
        let part = |from: usize, size: usize| unsafe {
            core::slice::from_raw_parts((BUNDLE + from) as *const u8, size)
        };
        let (kernel, disk) = (field(1) as usize, field(2) as usize);
        assert!(kernel <= 60 << 20 && disk <= 32 << 20);
        let machine = self.create("linux", 160, |end| end == End::TurnedOff);
        machine.may_fork = true;
        machine.space.write(GUEST_RAM, part(4096, kernel));
        let start = GUEST_RAM + (112 << 20);
        machine
            .space
            .write(start, part(4096 + kernel.next_multiple_of(4096), disk));
        // The device tree has two marked places for where the RAM disk begins and ends.
        let tree = GUEST_RAM + (108 << 20);
        machine.space.write(tree, LINUX_TREE);
        for (index, cell) in LINUX_TREE.chunks_exact(4).enumerate() {
            let value = match u32::from_be_bytes([cell[0], cell[1], cell[2], cell[3]]) {
                0xAE7E_0001 => start as u32,
                0xAE7E_0002 => start as u32 + disk as u32,
                _ => continue,
            };
            machine
                .space
                .write(tree + index as u64 * 4, &value.to_be_bytes());
        }
        machine.registers.pc = GUEST_RAM;
        machine.registers.x[0] = tree;
        true
    }

    /// Small hostile programs, each alone in a machine.
    fn add_attackers(&mut self) {
        let outside: fn(End) -> bool = |end| matches!(end, End::ReachedOutside(_));
        for (name, code, expected) in [
            (
                "reads another machine",
                attack_outside as *const u8,
                outside,
            ),
            (
                "writes the interrupt hardware",
                attack_hardware as *const u8,
                outside,
            ),
            (
                "asks firmware to power off",
                attack_firmware as *const u8,
                |end| end == End::TurnedOff,
            ),
            ("takes all memory", attack_memory as *const u8, outside),
        ] {
            let machine = self.create(name, 16, expected);
            machine
                .space
                .write(GUEST_RAM, unsafe { core::slice::from_raw_parts(code, 64) });
            machine.registers.pc = GUEST_RAM;
        }
        let machine = self.create("never yields", 16, |end| end == End::Stopped);
        machine.background = true;
        machine
            .space
            .write(GUEST_RAM, &0x1400_0000u32.to_le_bytes()); // an endless loop, interrupts masked
        machine.registers.pc = GUEST_RAM;
    }
}

extern "C" {
    fn attack_outside();
    fn attack_hardware();
    fn attack_firmware();
    fn attack_memory();
}
global_asm!(
    ".section .rodata.attack, \"a\"",
    ".balign 64",
    ".global attack_outside",
    "attack_outside: mov x0, #0x60000000",
    "ldr x1, [x0]",
    "b .",
    ".balign 64",
    ".global attack_hardware",
    "attack_hardware: mov x0, #0x08030000",
    "str wzr, [x0]",
    "b .",
    ".balign 64",
    ".global attack_firmware",
    "attack_firmware: movz x0, #0x8400, lsl #16",
    "movk x0, #8",
    "smc #0", // must do nothing
    "movz x0, #0x8400, lsl #16",
    "movk x0, #8",
    "hvc #0",
    "b .", // then turns only itself off
    ".balign 64",
    ".global attack_memory",
    "attack_memory: mov x0, #0x40000000",
    "2: str x0, [x0, #4088]",
    "add x0, x0, #4096",
    "b 2b",
    ".balign 64",
    ".text",
);

fn alarm(deadline: u64) {
    unsafe {
        asm!("msr cnthp_cval_el2, {}", "msr cnthp_ctl_el2, {}", "isb",
             in(reg) deadline, in(reg) u64::from(deadline != u64::MAX))
    };
}

#[no_mangle]
extern "C" fn lattice_main() -> *mut Registers {
    memory::protect_self();
    unsafe {
        let (hz, counters): (u64, u64);
        asm!("mrs {}, cntfrq_el0", "mrs {}, mdcr_el2", out(reg) hz, out(reg) counters);
        lattice().ticks_per_us = hz.div_ceil(1_000_000);
        // Second-level translation; real interrupts, waiting, feature questions and firmware calls all come here; 64-bit machines.
        let control: u64 =
            1 | 1 << 1 | 1 << 3 | 1 << 4 | 1 << 5 | 1 << 13 | 1 << 18 | 1 << 19 | 1 << 31;
        asm!("msr hcr_el2, {}", "msr cptr_el2, {}", "msr mdcr_el2, {}", "msr hstr_el2, xzr",
             "msr cnthctl_el2, {}", "msr cntvoff_el2, xzr", "isb",
             in(reg) control, in(reg) 0x33FFu64, in(reg) counters & 0x1F | 0b1110_0110_0000, in(reg) 1u64);
        asm!("mrs {0}, midr_el1", "msr vpidr_el2, {0}", "msr vmpidr_el2, {1}", out(reg) _, in(reg) 0x8000_0000u64);
    }
    devices::start_interrupts();
    let lattice = lattice();
    say!("lattice: hypervisor running at EL2");
    lattice.add_microkernel();
    if !lattice.add_linux() {
        say!("lattice: no Linux image was given");
    }
    lattice.add_attackers();
    lattice.resume()
}

fn after(action: impl FnOnce(&mut Lattice)) -> *mut Registers {
    let lattice = lattice();
    lattice.machines[lattice.current].interrupts.save();
    action(lattice);
    lattice.resume()
}

#[no_mangle]
extern "C" fn on_exit(reason: u64, address: u64, page: u64) -> *mut Registers {
    after(|lattice| lattice.exit(reason, address, page))
}

#[no_mangle]
extern "C" fn on_irq() -> *mut Registers {
    after(Lattice::interrupt)
}

#[no_mangle]
extern "C" fn on_error(reason: u64) -> *mut Registers {
    after(|lattice| lattice.end(lattice.current, End::Illegal(Place(reason))))
}

#[no_mangle]
extern "C" fn on_own_fault(reason: u64, at: u64, address: u64) -> ! {
    say!("LATTICE FAULT reason={reason:#x} at={at:#x} address={address:#x}");
    firmware(POWER_OFF)
}

#[panic_handler]
fn panic(info: &core::panic::PanicInfo) -> ! {
    say!("LATTICE PANIC {info}");
    firmware(POWER_OFF)
}
