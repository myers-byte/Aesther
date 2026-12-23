//! AETHER microkernel.
//!
//! The kernel provides five things: address spaces, time-budgeted threads, message
//! passing, capabilities and fault delivery. Drivers, supervision and policy run in
//! user mode. The kernel never reads or writes user memory: messages travel in
//! registers, so there is no user pointer to validate.

#![no_std]
#![no_main]

mod machine;

use core::fmt::Write;
use core::ptr::addr_of_mut;
use machine::{Access, Found, Interrupt, Space, PAGE, STACK_TOP, USER_BASE, USER_SPAN};

core::arch::global_asm!(include_str!("boot.s"));

static USER: &[u8] = include_bytes!(env!("AETHER_MK_USER"));

const TASKS: usize = 11;
const LINES: usize = 96;
const SLOTS: usize = 16;
const ENDPOINTS: usize = 7;
const STACK_PAGES: usize = 4;

pub const OK: u64 = 0;
const E_CAP: u64 = 1; // the slot does not hold what the call needs
const E_ARG: u64 = 2;
const E_GONE: u64 = 3; // the other side was stopped
const E_LATE: u64 = 4; // the device did not answer in time

const SEND: u8 = 1;
const RECEIVE: u8 = 2;
const GRANT: u8 = 4; // the holder may pass this capability on, once

#[derive(Clone, Copy, PartialEq)]
enum Object {
    Endpoint { id: usize, badge: u64 },
    Task { id: usize },
    Interrupt { line: usize },
    Power,
}

/// Authority over one object. `parent` links copies so that a grant can be revoked everywhere.
#[derive(Clone, Copy)]
struct Capability {
    object: Object,
    rights: u8,
    id: u32,
    parent: u32,
}

#[derive(Clone, Copy, PartialEq)]
enum State {
    Ready,
    Stopped,
    Sleeping {
        until: u64,
    },
    Sending {
        endpoint: usize,
        order: u64,
        call: bool,
    },
    Receiving {
        endpoint: usize,
    },
    AwaitingReply {
        from: usize,
    },
    AwaitingInterrupt {
        line: usize,
        until: u64,
    },
}

#[repr(C)]
#[derive(Clone, Copy)]
struct Context {
    x: [u64; 31],
    sp: u64,
    pc: u64,
    pstate: u64,
}

#[derive(Clone, Copy)]
struct Message {
    words: [u64; 4],
    badge: u64,
    grant: Option<Capability>,
}

#[derive(Clone, Copy)]
struct Task {
    context: Context, // first, so its address is the task's address
    state: State,
    space: Space,
    caps: [Option<Capability>; SLOTS],
    outgoing: Message,
    reply_to: Option<usize>,
    faulted: bool,
    priority: u8,
    budget: u32, // ticks this task may use in each period
    period: u32,
    left: u32,
    refill_at: u64,
    last_run: u64,
    starts: u64,
    hints: [u64; 2], // passed to the program each time it starts
}

const NO_MESSAGE: Message = Message {
    words: [0; 4],
    badge: 0,
    grant: None,
};
const NO_TASK: Task = Task {
    context: Context {
        x: [0; 31],
        sp: 0,
        pc: 0,
        pstate: 0,
    },
    state: State::Stopped,
    space: Space::EMPTY,
    caps: [None; SLOTS],
    outgoing: NO_MESSAGE,
    reply_to: None,
    faulted: false,
    priority: 0,
    budget: 1,
    period: 1,
    left: 0,
    refill_at: 0,
    last_run: 0,
    starts: 0,
    hints: [0; 2],
};

struct Kernel {
    tasks: [Task; TASKS],
    current: usize,
    now: u64,
    order: u64,
    next_cap: u32,
    rang: [bool; LINES], // interrupts that arrived while nobody was waiting
}

static mut KERNEL: Kernel = Kernel {
    tasks: [NO_TASK; TASKS],
    current: 0,
    now: 0,
    order: 0,
    next_cap: 1,
    rang: [false; LINES],
};

/// One core, and interrupts stay masked in the kernel, so this reference is always unique.
fn kernel() -> &'static mut Kernel {
    unsafe { &mut *addr_of_mut!(KERNEL) }
}

fn word(offset: usize, size: usize) -> usize {
    USER[offset..offset + size]
        .iter()
        .rev()
        .fold(0, |value, byte| value << 8 | *byte as usize)
}

impl Kernel {
    // --- tasks -------------------------------------------------------------

    /// Copy the user program into a task's own pages. A restart erases everything the old run wrote.
    fn load(&mut self, id: usize) {
        let space = self.tasks[id].space;
        let (table, size, count) = (word(32, 8), word(54, 2), word(56, 2));
        assert!(USER.starts_with(b"\x7fELF"));
        for index in 0..count {
            let header = table + index * size;
            if word(header, 4) != 1 {
                continue;
            }
            let (flags, offset, va) = (
                word(header + 4, 4),
                word(header + 8, 8),
                word(header + 16, 8),
            );
            let (stored, total) = (word(header + 32, 8), word(header + 40, 8));
            let access = match flags {
                5 => Access::ReadExecute,
                6 => Access::ReadWrite,
                _ => panic!("user program has an unsupported segment"),
            };
            for step in 0..total.div_ceil(PAGE) {
                let page = space.page(va + step * PAGE).unwrap_or_else(|| {
                    let page = machine::frame();
                    space.map(va + step * PAGE, page, access);
                    page
                });
                machine::clear(page);
                let from = step * PAGE;
                if from < stored {
                    let bytes = &USER[offset + from..offset + stored.min(from + PAGE)];
                    unsafe {
                        core::ptr::copy_nonoverlapping(bytes.as_ptr(), page as *mut u8, bytes.len())
                    };
                }
            }
        }
        for step in 1..=STACK_PAGES {
            let va = STACK_TOP - step * PAGE; // the page below stays unmapped and catches overflow
            let page = space.page(va).unwrap_or_else(|| {
                let page = machine::frame();
                space.map(va, page, Access::ReadWrite);
                page
            });
            machine::clear(page);
        }
        space.flush();
        let task = &mut self.tasks[id];
        task.context = Context {
            x: [0; 31],
            sp: STACK_TOP as u64,
            pc: word(24, 8) as u64,
            pstate: 0,
        };
        task.context.x[0] = id as u64;
        task.context.x[1] = task.starts;
        task.context.x[2..4].copy_from_slice(&task.hints);
        task.starts += 1;
        task.reply_to = None;
        task.faulted = false;
        task.state = State::Ready;
    }

    fn create(&mut self, id: usize, priority: u8, budget: u32, period: u32) {
        assert!(budget > 0 && budget <= period);
        let task = &mut self.tasks[id];
        task.space = Space::new(id as u64 + 1);
        (task.priority, task.budget, task.period, task.left) = (priority, budget, period, budget);
        self.load(id);
    }

    fn give(&mut self, id: usize, slot: usize, object: Object, rights: u8) {
        let cap = Capability {
            object,
            rights,
            id: self.next_cap,
            parent: 0,
        };
        self.next_cap += 1;
        self.tasks[id].caps[slot] = Some(cap);
    }

    /// Stop a task and release everyone waiting for it.
    fn stop(&mut self, id: usize) {
        self.tasks[id].state = State::Stopped;
        self.tasks[id].reply_to = None;
        for task in self.tasks.iter_mut() {
            if task.reply_to == Some(id) {
                task.reply_to = None;
            }
            if task.state == (State::AwaitingReply { from: id }) {
                task.state = State::Ready;
                task.context.x[0] = E_GONE;
            }
        }
    }

    // --- scheduling --------------------------------------------------------

    /// A task that owes someone a reply runs at the caller's priority, so a busy middle task cannot delay both.
    fn priority(&self, id: usize) -> u8 {
        let mut highest = self.tasks[id].priority;
        let mut chain = [id; TASKS];
        let (mut head, mut tail) = (0, 1);
        while head < tail {
            for (other, task) in self.tasks.iter().enumerate() {
                if task.state == (State::AwaitingReply { from: chain[head] })
                    && !chain[..tail].contains(&other)
                {
                    highest = highest.max(task.priority);
                    chain[tail] = other;
                    tail += 1;
                }
            }
            head += 1;
        }
        highest
    }

    fn tick(&mut self) {
        self.now += 1;
        let now = self.now;
        let current = self.current;
        if self.tasks[current].state == State::Ready {
            self.tasks[current].left = self.tasks[current].left.saturating_sub(1);
        }
        for task in self.tasks.iter_mut() {
            if task.refill_at <= now {
                task.refill_at = now + task.period as u64;
                task.left = task.budget;
            }
            match task.state {
                State::Sleeping { until } if until <= now => task.state = State::Ready,
                State::AwaitingInterrupt { until, .. } if until <= now => {
                    task.state = State::Ready;
                    task.context.x[0] = E_LATE;
                }
                _ => {}
            }
        }
    }

    /// Highest priority first, least recently run among equals. Tasks with no budget left wait.
    fn schedule(&mut self) -> *mut Context {
        loop {
            let next = (0..TASKS)
                .filter(|&id| self.tasks[id].state == State::Ready && self.tasks[id].left > 0)
                .max_by_key(|&id| {
                    (
                        self.priority(id),
                        core::cmp::Reverse(self.tasks[id].last_run),
                    )
                });
            if let Some(id) = next {
                self.current = id;
                self.order += 1;
                self.tasks[id].last_run = self.order;
                self.tasks[id].space.activate();
                return &mut self.tasks[id].context;
            }
            machine::wait_for_interrupt();
            self.interrupt();
        }
    }

    fn interrupt(&mut self) {
        match machine::take_interrupt() {
            Interrupt::None => {}
            Interrupt::Tick => self.tick(),
            Interrupt::Device(line) => {
                let waiting = self.tasks.iter_mut().find(
                    |task| matches!(task.state, State::AwaitingInterrupt { line: wanted, .. } if wanted == line),
                );
                match waiting {
                    Some(task) => {
                        task.state = State::Ready;
                        task.context.x[0] = OK;
                    }
                    None => self.rang[line] = true,
                }
            }
        }
    }

    // --- messages ----------------------------------------------------------

    fn endpoint(&self, slot: u64, right: u8) -> Option<(usize, u64)> {
        match self.cap(slot)? {
            Capability {
                object: Object::Endpoint { id, badge },
                rights,
                ..
            } if rights & right != 0 => Some((id, badge)),
            _ => None,
        }
    }

    fn cap(&self, slot: u64) -> Option<Capability> {
        *self.tasks[self.current]
            .caps
            .get(usize::try_from(slot).ok()?)?
    }

    fn deliver(&mut self, from: usize, to: usize, message: Message, call: bool) {
        let granted = self.accept(to, message.grant);
        let target = &mut self.tasks[to];
        target.context.x[0] = OK;
        target.context.x[1] = message.badge;
        target.context.x[2..6].copy_from_slice(&message.words);
        target.context.x[6] = granted;
        target.state = State::Ready;
        target.reply_to = call.then_some(from);
        self.tasks[from].state = match (call, self.tasks[from].faulted) {
            (_, true) => State::Stopped,
            (true, _) => State::AwaitingReply { from: to },
            _ => State::Ready,
        };
    }

    /// Put a passed capability into a free slot and return its number, or `u64::MAX`.
    fn accept(&mut self, to: usize, grant: Option<Capability>) -> u64 {
        let slots = &mut self.tasks[to].caps;
        match (grant, slots.iter().position(Option::is_none)) {
            (Some(cap), Some(slot)) => {
                slots[slot] = Some(cap);
                slot as u64
            }
            _ => u64::MAX,
        }
    }

    /// Read a "slot plus one" argument. The copy that is passed on cannot be passed on again.
    fn grant(&mut self, argument: u64) -> Result<Option<Capability>, ()> {
        match argument.checked_sub(1) {
            None => Ok(None),
            Some(slot) => match self.cap(slot) {
                Some(cap) if cap.rights & GRANT != 0 => Ok(Some(self.copy(cap, !GRANT, None))),
                _ => Err(()),
            },
        }
    }

    fn send(&mut self, from: usize, endpoint: usize, message: Message, call: bool) {
        match self
            .tasks
            .iter()
            .position(|task| task.state == State::Receiving { endpoint })
        {
            Some(to) => self.deliver(from, to, message, call),
            None => {
                self.order += 1;
                self.tasks[from].outgoing = message;
                self.tasks[from].state = State::Sending {
                    endpoint,
                    order: self.order,
                    call,
                };
            }
        }
    }

    fn receive(&mut self, endpoint: usize) {
        let me = self.current;
        let waiting = self
            .tasks
            .iter()
            .enumerate()
            .filter_map(|(id, task)| match task.state {
                State::Sending {
                    endpoint: at,
                    order,
                    call,
                } if at == endpoint => Some((order, id, call)),
                _ => None,
            });
        match waiting.min() {
            Some((_, from, call)) => {
                let message = self.tasks[from].outgoing;
                if !call {
                    self.tasks[from].context.x[0] = OK;
                }
                self.deliver(from, me, message, call);
            }
            None => self.tasks[me].state = State::Receiving { endpoint },
        }
    }

    // --- capabilities ------------------------------------------------------

    /// Remove every copy made from a capability, in every task, but keep the original.
    fn revoke(&mut self, root: u32) {
        let mut doomed = [0u32; TASKS * SLOTS + 1];
        doomed[0] = root;
        let (mut head, mut tail) = (0, 1);
        while head < tail {
            for task in self.tasks.iter_mut() {
                let queued = task.outgoing.grant.filter(|cap| cap.parent == doomed[head]);
                if queued.is_some() {
                    task.outgoing.grant = None;
                }
                for slot in task.caps.iter_mut() {
                    if let Some(cap) = slot.filter(|cap| cap.parent == doomed[head]) {
                        doomed[tail] = cap.id;
                        tail += 1;
                        *slot = None;
                    }
                }
            }
            head += 1;
        }
    }

    fn copy(&mut self, cap: Capability, rights: u8, badge: Option<u64>) -> Capability {
        let object = match (cap.object, badge) {
            (Object::Endpoint { id, badge: 0 }, Some(badge)) => Object::Endpoint { id, badge },
            (object, _) => object, // a badge, once set, identifies the holder and cannot be changed
        };
        let id = self.next_cap;
        self.next_cap += 1;
        Capability {
            object,
            rights: cap.rights & rights,
            id,
            parent: cap.id,
        }
    }

    // --- system calls ------------------------------------------------------

    fn call(&mut self) {
        let me = self.current;
        let x = self.tasks[me].context.x;
        let result = match x[8] {
            0 => OK, // yield
            // send(slot, w0..w3, grant slot + 1) and call(…), which also waits for the reply
            1 | 3 => match self.endpoint(x[0], SEND) {
                None => E_CAP,
                Some((endpoint, badge)) => {
                    let Ok(grant) = self.grant(x[5]) else {
                        return self.tasks[me].context.x[0] = E_CAP;
                    };
                    let message = Message {
                        words: [x[1], x[2], x[3], x[4]],
                        badge,
                        grant,
                    };
                    self.tasks[me].context.x[0] = OK;
                    return self.send(me, endpoint, message, x[8] == 3);
                }
            },
            2 => match self.endpoint(x[0], RECEIVE) {
                None => E_CAP,
                Some((endpoint, ..)) => return self.receive(endpoint),
            },
            // reply(w0..w3, grant slot + 1)
            4 => match (self.tasks[me].reply_to, self.grant(x[4])) {
                (None, _) => E_GONE,
                (_, Err(())) => E_CAP,
                (Some(caller), Ok(grant)) => {
                    self.tasks[me].reply_to = None;
                    let granted = self.accept(caller, grant);
                    let context = &mut self.tasks[caller].context;
                    context.x[0] = OK;
                    context.x[2..6].copy_from_slice(&x[0..4]);
                    context.x[6] = granted;
                    self.tasks[caller].state = State::Ready;
                    OK
                }
            },
            5 => {
                return self.tasks[me].state = State::Sleeping {
                    until: self.now + x[0].clamp(1, 1 << 32),
                }
            }
            // copy(slot, to, rights, badge): the copy never has more rights than the original
            6 => match (self.cap(x[0]), usize::try_from(x[1])) {
                (Some(cap), Ok(to)) if to < SLOTS && self.tasks[me].caps[to].is_none() => {
                    if x[2] as u8 & !cap.rights != 0 {
                        E_CAP
                    } else {
                        self.tasks[me].caps[to] =
                            Some(self.copy(cap, x[2] as u8, (x[3] != 0).then_some(x[3])));
                        OK
                    }
                }
                (None, _) => E_CAP,
                _ => E_ARG,
            },
            7 => match self.cap(x[0]) {
                Some(cap) => {
                    self.revoke(cap.id);
                    OK
                }
                None => E_CAP,
            },
            8 => match self.cap(x[0]) {
                Some(Capability {
                    object: Object::Task { id },
                    ..
                }) if id != me => {
                    self.stop(id);
                    self.load(id);
                    OK
                }
                _ => E_CAP,
            },
            9 => match self.cap(x[0]) {
                Some(Capability {
                    object: Object::Power,
                    ..
                }) => machine::power_off(),
                _ => E_CAP,
            },
            // wait for a device's interrupt, for at most x1 ticks
            10 => match self.cap(x[0]) {
                Some(Capability {
                    object: Object::Interrupt { line },
                    ..
                }) => {
                    if core::mem::take(&mut self.rang[line]) {
                        OK
                    } else {
                        self.tasks[me].state = State::AwaitingInterrupt {
                            line,
                            until: self.now + x[1].clamp(1, 1 << 32),
                        };
                        return machine::open_line(line, true);
                    }
                }
                _ => E_CAP,
            },
            _ => E_ARG,
        };
        self.tasks[me].context.x[0] = result;
    }

    /// A task broke a rule the hardware enforces. Stop it and tell its supervisor.
    fn fault(&mut self, reason: u64, address: u64) {
        let id = self.current;
        let pc = self.tasks[id].context.pc;
        self.stop(id);
        self.tasks[id].faulted = true;
        let words = [id as u64, reason, address, pc];
        let message = Message {
            words,
            badge: FAULT_BADGE,
            grant: None,
        };
        self.send(id, FAULTS, message, false);
    }
}

impl Kernel {
    /// Start a driver with exactly one device: its registers, its interrupt and some memory to share with it.
    fn add_driver(&mut self, id: usize, endpoint: usize, device: Found) {
        self.create(id, 5, 10, 10);
        let space = self.tasks[id].space;
        space.map(machine::DEVICE_VA, device.page, Access::Device);
        let memory = machine::frame();
        for page in 0..machine::DMA_PAGES {
            let real = if page == 0 { memory } else { machine::frame() };
            assert!(real == memory + page * PAGE); // devices need it in one piece
            space.map(machine::DMA_VA + page * PAGE, real, Access::ReadWrite);
        }
        self.tasks[id].hints = [memory as u64, device.offset as u64];
        self.tasks[id].context.x[2..4].copy_from_slice(&[memory as u64, device.offset as u64]);
        self.give(
            id,
            0,
            Object::Endpoint {
                id: endpoint,
                badge: 0,
            },
            RECEIVE,
        );
        self.give(id, 2, Object::Interrupt { line: device.line }, RECEIVE);
        self.give(
            TESTER,
            id - DRIVERS + 2,
            Object::Endpoint {
                id: endpoint,
                badge: 0,
            },
            SEND,
        );
        self.give(0, id, Object::Task { id }, SEND);
    }
}

const DRIVERS: usize = 6; // the first driver's task number; disk, network, random numbers, clock
const TESTER: usize = 10;
const FAULTS: usize = 0;
const CONSOLE: usize = 1;
const SERVICE: usize = 2;
const FAULT_BADGE: u64 = 0xFA17;

#[no_mangle]
extern "C" fn kernel_main() -> *mut Context {
    let kernel = kernel();
    assert!(ENDPOINTS > SERVICE);
    // id: 0 supervisor, 1 console driver, 2 server, 3 client, 4 intruder, 5 hog, 6 to 9 drivers, 10 tester
    for (id, priority, budget, period) in [
        (0, 4, 10, 10),
        (1, 5, 10, 10),
        (2, 2, 10, 10),
        (3, 2, 10, 10),
        (4, 2, 10, 10),
        (5, 7, 2, 10),
    ] {
        kernel.create(id, priority, budget, period);
    }
    kernel.tasks[1]
        .space
        .map(machine::DEVICE_VA, machine::UART, Access::Device);
    kernel.give(
        0,
        0,
        Object::Endpoint {
            id: FAULTS,
            badge: 0,
        },
        SEND | RECEIVE | GRANT,
    );
    kernel.give(
        0,
        2,
        Object::Endpoint {
            id: SERVICE,
            badge: 0,
        },
        SEND | GRANT,
    );
    kernel.give(0, 3, Object::Task { id: 4 }, SEND);
    kernel.give(0, 4, Object::Power, SEND);
    kernel.give(
        1,
        0,
        Object::Endpoint {
            id: CONSOLE,
            badge: 0,
        },
        RECEIVE,
    );
    kernel.give(
        2,
        0,
        Object::Endpoint {
            id: SERVICE,
            badge: 0,
        },
        RECEIVE,
    );
    for id in [0, 3, 4] {
        kernel.give(
            id,
            1,
            Object::Endpoint {
                id: CONSOLE,
                badge: id as u64,
            },
            SEND,
        );
    }
    for id in [3, 4] {
        kernel.give(
            id,
            0,
            Object::Endpoint {
                id: FAULTS,
                badge: id as u64,
            },
            SEND,
        );
    }
    let mut found = 0;
    for (index, device) in [
        machine::find_device(2),
        machine::find_device(1),
        machine::find_device(4),
        machine::find_clock(),
    ]
    .into_iter()
    .enumerate()
    {
        if let Some(device) = device {
            kernel.add_driver(DRIVERS + index, SERVICE + 1 + index, device);
            found |= 1 << index;
        }
    }
    if found != 0 {
        kernel.create(TESTER, 3, 10, 10);
        kernel.tasks[TESTER].context.x[2] = found;
        kernel.give(
            TESTER,
            0,
            Object::Endpoint {
                id: FAULTS,
                badge: TESTER as u64,
            },
            SEND,
        );
        kernel.give(
            TESTER,
            1,
            Object::Endpoint {
                id: CONSOLE,
                badge: TESTER as u64,
            },
            SEND,
        );
    }
    kernel.tasks[0].context.x[2] = found;
    machine::start_memory(&kernel.tasks[0].space);
    machine::start_timer();
    kernel.schedule()
}

#[no_mangle]
extern "C" fn on_sync(esr: u64, far: u64) -> *mut Context {
    let kernel = kernel();
    match esr >> 26 {
        0x15 => kernel.call(),
        reason => kernel.fault(reason, far),
    }
    kernel.schedule()
}

#[no_mangle]
extern "C" fn on_irq() -> *mut Context {
    let kernel = kernel();
    kernel.interrupt();
    kernel.schedule()
}

#[no_mangle]
extern "C" fn on_kernel_fault(esr: u64, elr: u64, far: u64) -> ! {
    let _ = writeln!(
        machine::Emergency,
        "KERNEL FAULT esr={esr:#x} pc={elr:#x} address={far:#x}"
    );
    machine::power_off()
}

#[panic_handler]
fn panic(info: &core::panic::PanicInfo) -> ! {
    let _ = writeln!(machine::Emergency, "KERNEL PANIC {info}");
    machine::power_off()
}

const _: () = assert!(USER_BASE % (1 << 30) == 0 && USER_SPAN == 512 * PAGE);
