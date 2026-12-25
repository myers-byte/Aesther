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
use core::sync::atomic::{AtomicBool, Ordering};
use machine::{Access, Found, Interrupt, Space, HEAP_VA, PAGE, SHARED_VA, STACK_TOP, USER_BASE, USER_SPAN};

core::arch::global_asm!(include_str!("boot.s"));

static TESTS: &[u8] = include_bytes!(env!("AETHER_MK_USER")); // checks the kernel, then switches off
static SYSTEM: &[u8] = include_bytes!(env!("AETHER_MK_SYSTEM")); // the live system: shell, files, network, apps

pub const CORES: usize = 4;
const TASKS: usize = 11;
const LINES: usize = 96;
const SLOTS: usize = 16;
const ENDPOINTS: usize = 10;
const STACK_PAGES: usize = 16;

pub const OK: u64 = 0;
const E_CAP: u64 = 1; // the slot does not hold what the call needs
const E_ARG: u64 = 2;
const E_GONE: u64 = 3; // the other side was stopped
const E_LATE: u64 = 4; // nothing happened in time

const SEND: u8 = 1;
const RECEIVE: u8 = 2;
const GRANT: u8 = 4; // the holder may pass this capability on, once

#[derive(Clone, Copy, PartialEq)]
enum Object {
    Endpoint { id: usize, badge: u64 },
    Task { id: usize },
    Interrupt { line: usize },
    Power,
    Observe,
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
        until: u64, // 0 waits for ever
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
    core: Option<usize>, // the core running it now
    doomed: bool,        // to be stopped by the core that runs it
    ticks: u64,          // time used since the board started
    heap: usize,         // pages in use, of `held` that it once had, of `quota` that it may have
    held: usize,
    quota: usize,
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
    core: None,
    doomed: false,
    ticks: 0,
    heap: 0,
    held: 0,
    quota: 0,
};

struct Kernel {
    tasks: [Task; TASKS],
    current: [usize; CORES],
    idle: [bool; CORES],
    cores: usize,
    now: u64,
    order: u64,
    next_cap: u32,
    rang: [bool; LINES], // interrupts that arrived while nobody was waiting
    signals: [u64; ENDPOINTS], // bits set for whoever receives there next
    bound: [Option<(usize, u64)>; LINES], // interrupts delivered as signals
    program: &'static [u8],
    code: [usize; 512], // pages of code, the same for every task
}

static mut KERNEL: Kernel = Kernel {
    tasks: [NO_TASK; TASKS],
    current: [0; CORES],
    idle: [false; CORES],
    cores: 1,
    now: 0,
    order: 0,
    next_cap: 1,
    rang: [false; LINES],
    signals: [0; ENDPOINTS],
    bound: [None; LINES],
    program: &[],
    code: [0; 512],
};
static BUSY: AtomicBool = AtomicBool::new(false);

/// One core at a time is in the kernel, with interrupts masked, so this reference is always unique.
/// Whoever takes it hands it back with `leave` as the last thing before a task runs.
fn enter() -> &'static mut Kernel {
    while BUSY
        .compare_exchange_weak(false, true, Ordering::Acquire, Ordering::Relaxed)
        .is_err()
    {
        core::hint::spin_loop();
    }
    unsafe { &mut *addr_of_mut!(KERNEL) }
}

fn leave() {
    BUSY.store(false, Ordering::Release);
}

#[repr(C, align(16))]
struct Stack([u8; 16384]);
static mut STACKS: [Stack; CORES - 1] = [const { Stack([0; 16384]) }; CORES - 1];

fn word(program: &[u8], offset: usize, size: usize) -> usize {
    program[offset..offset + size]
        .iter()
        .rev()
        .fold(0, |value, byte| value << 8 | *byte as usize)
}

impl Kernel {
    // --- tasks -------------------------------------------------------------

    /// Copy the user program into a task's own pages. A restart erases everything the old run wrote.
    fn load(&mut self, id: usize) {
        let (space, program) = (self.tasks[id].space, self.program);
        let word = |offset, size| word(program, offset, size);
        let (table, size, count) = (word(32, 8), word(54, 2), word(56, 2));
        assert!(program.starts_with(b"\x7fELF"));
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
                if access == Access::ReadExecute {
                    // Nobody can write to code, so every task runs the same copy.
                    let known = &mut self.code[(va - USER_BASE) / PAGE + step];
                    if space.page(va + step * PAGE).is_some() {
                        continue;
                    }
                    if *known != 0 {
                        space.map(va + step * PAGE, *known, access);
                        continue;
                    }
                    *known = machine::frame();
                    space.map(va + step * PAGE, *known, access);
                }
                let page = space.page(va + step * PAGE).unwrap_or_else(|| {
                    let page = machine::frame();
                    space.map(va + step * PAGE, page, access);
                    page
                });
                machine::clear(page);
                let from = step * PAGE;
                if from < stored {
                    let bytes = &program[offset + from..offset + stored.min(from + PAGE)];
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
        for step in 0..self.tasks[id].held {
            machine::clear(space.page(HEAP_VA + step * PAGE).unwrap());
        }
        space.flush();
        self.tasks[id].heap = 0;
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
        while let Some(core) = self.tasks[id].core.filter(|&core| core != machine::core()) {
            self.tasks[id].doomed = true;
            machine::nudge(core);
            leave(); // that core needs to come in to let go of it
            core::hint::spin_loop();
            enter();
        }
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

    /// Charge the running task for the last tick.
    fn tick(&mut self) {
        let core = machine::core();
        let running = &mut self.tasks[self.current[core]];
        if !self.idle[core] && running.state == State::Ready {
            running.left = running.left.saturating_sub(1);
            running.ticks += 1;
        }
    }

    /// Look at the clock, and wake whoever is due. Nobody counts ticks, so idle cores can sleep through them.
    fn time(&mut self) {
        let now = machine::ticks();
        if now <= self.now {
            return;
        }
        self.now = now;
        for task in self.tasks.iter_mut() {
            if task.refill_at <= now {
                task.refill_at = now + task.period as u64;
                task.left = task.budget;
            }
            match task.state {
                State::Sleeping { until } if until <= now => task.state = State::Ready,
                State::AwaitingInterrupt { until, .. } | State::Receiving { until, .. } if until != 0 && until <= now => {
                    task.state = State::Ready;
                    task.context.x[0] = E_LATE;
                }
                _ => {}
            }
        }
    }

    /// When the next task must be woken.
    fn deadline(&self) -> Option<u64> {
        self.tasks
            .iter()
            .filter_map(|task| match task.state {
                State::Sleeping { until } => Some(until),
                State::AwaitingInterrupt { until, .. } | State::Receiving { until, .. } if until != 0 => Some(until),
                State::Ready if task.left == 0 => Some(task.refill_at),
                _ => None,
            })
            .min()
    }

    /// Highest priority first, least recently run among equals. Tasks with no budget left wait.
    fn next(&self) -> Option<usize> {
        (0..TASKS)
            .filter(|&id| {
                let task = &self.tasks[id];
                task.state == State::Ready && task.left > 0 && task.core.is_none()
            })
            .max_by_key(|&id| {
                (
                    self.priority(id),
                    core::cmp::Reverse(self.tasks[id].last_run),
                )
            })
    }

    /// Choose what this core runs now, and leave the kernel.
    fn schedule(&mut self) -> *mut Context {
        let core = machine::core();
        let last = self.current[core];
        if self.tasks[last].core == Some(core) {
            self.tasks[last].core = None;
            if core::mem::take(&mut self.tasks[last].doomed) {
                self.tasks[last].state = State::Stopped;
            }
        }
        let mut slept = false;
        loop {
            if let Some(id) = self.next() {
                if slept {
                    machine::wake_in(1);
                }
                self.current[core] = id;
                self.order += 1;
                self.tasks[id].last_run = self.order;
                self.tasks[id].core = Some(core);
                self.tasks[id].space.activate();
                if self.next().is_some() {
                    if let Some(other) = (0..self.cores).find(|&other| self.idle[other]) {
                        self.idle[other] = false;
                        machine::nudge(other);
                    }
                }
                let context = &mut self.tasks[id].context as *mut Context;
                leave();
                return context;
            }
            self.idle[core] = true;
            slept = true;
            // A core that runs something looks at the clock every tick. The last one to rest sets an alarm.
            let last = (0..self.cores).all(|other| self.idle[other]);
            match self.deadline().filter(|_| last) {
                Some(until) => machine::wake_in(until.saturating_sub(self.now).max(1)),
                None => machine::no_alarm(),
            }
            leave();
            machine::wait_for_interrupt();
            enter();
            self.interrupt();
            self.idle[core] = false;
        }
    }

    fn interrupt(&mut self) {
        self.time();
        match machine::take_interrupt() {
            Interrupt::None => {}
            Interrupt::Tick => self.tick(),
            Interrupt::Device(line) if self.bound[line].is_some() => {
                let (endpoint, bits) = self.bound[line].unwrap();
                self.signal(endpoint, bits);
            }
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

    /// Set bits for whoever receives at an endpoint. Never waits, and says nothing about who sent it.
    fn signal(&mut self, endpoint: usize, bits: u64) {
        self.signals[endpoint] |= bits;
        let waiting = self.tasks.iter().position(
            |task| matches!(task.state, State::Receiving { endpoint: at, .. } if at == endpoint),
        );
        if let Some(to) = waiting {
            self.take_signals(to, endpoint);
        }
    }

    fn take_signals(&mut self, to: usize, endpoint: usize) {
        let bits = core::mem::take(&mut self.signals[endpoint]);
        let task = &mut self.tasks[to];
        task.context.x[0] = OK;
        task.context.x[1] = SIGNAL_BADGE;
        task.context.x[2..6].copy_from_slice(&[bits, 0, 0, 0]);
        task.context.x[6] = u64::MAX;
        task.reply_to = None;
        task.state = State::Ready;
    }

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
        *self.tasks[self.current[machine::core()]]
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
            .position(|task| matches!(task.state, State::Receiving { endpoint: at, .. } if at == endpoint))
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

    fn receive(&mut self, endpoint: usize, ticks: u64) {
        let me = self.current[machine::core()];
        if self.signals[endpoint] != 0 {
            return self.take_signals(me, endpoint);
        }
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
            None => {
                let until = if ticks == 0 { 0 } else { self.now + ticks.min(1 << 32) };
                self.tasks[me].state = State::Receiving { endpoint, until }
            }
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
        let me = self.current[machine::core()];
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
                Some((endpoint, ..)) => return self.receive(endpoint, x[1]), // for at most x1 ticks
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
            // more memory: x0 pages, answered with where they begin
            11 => {
                let task = &mut self.tasks[me];
                let wanted = usize::try_from(x[0]).unwrap_or(usize::MAX);
                if wanted == 0 || wanted > task.quota - task.heap {
                    E_ARG
                } else {
                    let begin = task.heap;
                    while task.held < begin + wanted {
                        task.space.map(HEAP_VA + task.held * PAGE, machine::frame(), Access::ReadWrite);
                        task.held += 1;
                    }
                    task.heap += wanted;
                    task.context.x[1] = (HEAP_VA + begin * PAGE) as u64;
                    OK
                }
            }
            // signal(slot, bits)
            12 => match self.endpoint(x[0], SEND) {
                Some((endpoint, _)) if x[1] != 0 => {
                    self.signal(endpoint, x[1]);
                    OK
                }
                Some(_) => E_ARG,
                None => E_CAP,
            },
            // from now on this interrupt sets bits at an endpoint of mine; also opens the line again
            13 => match (self.cap(x[0]), self.endpoint(x[1], RECEIVE)) {
                (Some(Capability { object: Object::Interrupt { line }, .. }), Some((endpoint, _))) => {
                    self.bound[line] = Some((endpoint, x[2]));
                    if core::mem::take(&mut self.rang[line]) {
                        self.signal(endpoint, x[2]);
                    } else {
                        machine::open_line(line, true);
                    }
                    OK
                }
                _ => E_CAP,
            },
            // look at task x1, for whoever may observe; or at the whole system
            14 => match self.cap(x[0]) {
                Some(Capability { object: Object::Observe, .. }) => {
                    let answer = match self.tasks.get(x[1] as usize) {
                        Some(task) => {
                            let state = match task.state {
                                _ if task.core.is_some() && x[1] as usize != me => 1,
                                State::Ready if x[1] as usize == me => 1,
                                State::Ready => 2,
                                State::Stopped => 0,
                                State::Receiving { .. } => 3,
                                _ => 4,
                            };
                            let core = task.core.map_or(u64::MAX, |core| core as u64);
                            let pages = (task.heap + STACK_PAGES) as u64;
                            [state | task.starts << 8, task.ticks, pages, core]
                        }
                        None => [self.now, self.cores as u64, machine::free_frames() as u64, TASKS as u64],
                    };
                    self.tasks[me].context.x[2..6].copy_from_slice(&answer);
                    OK
                }
                _ => E_CAP,
            },
            _ => E_ARG,
        };
        self.tasks[me].context.x[0] = result;
    }

    /// A task broke a rule the hardware enforces. Stop it and tell its supervisor.
    fn fault(&mut self, reason: u64, address: u64) {
        let id = self.current[machine::core()];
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
    fn start_driver(&mut self, id: usize, endpoint: usize, device: Found) {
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
    }

    fn add_driver(&mut self, id: usize, endpoint: usize, device: Found) {
        self.start_driver(id, endpoint, device);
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
const SIGNAL_BADGE: u64 = 0x516;

#[no_mangle]
extern "C" fn kernel_main() -> *mut Context {
    machine::start_memory(&Space::new(0));
    let board = machine::read_board();
    let kernel = enter();
    if board.live {
        kernel.start_system();
    } else {
        kernel.start_tests();
    }
    machine::start_timer();
    for core in 1..board.cores {
        let stack = unsafe { addr_of_mut!(STACKS[core - 1]) as usize + size_of::<Stack>() };
        if !machine::start_core(core, stack) {
            break;
        }
        kernel.cores += 1;
    }
    kernel.schedule()
}

#[no_mangle]
extern "C" fn secondary_main() -> *mut Context {
    let first = unsafe { (*addr_of_mut!(KERNEL)).tasks[0].space };
    machine::enable_memory(&first);
    let kernel = enter();
    machine::start_timer();
    // Nothing runs here yet, so `current` still names a task that may be running elsewhere.
    kernel.schedule()
}

impl Kernel {
    fn start_tests(&mut self) {
        let kernel = self;
        kernel.program = TESTS;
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
    }

    /// The live system. Task numbers and slots are described in `system/src/main.rs`.
    fn start_system(&mut self) {
        use roles::*;
        self.program = SYSTEM;
        let port = |id| Object::Endpoint { id, badge: 0 };
        for (id, priority, budget, period, pages) in [
            (SUPERVISOR, 6, 10, 10, 64),
            (TERMINAL, 5, 10, 10, 64),
            (SHELL, 4, 10, 10, 1024),
            (APPS, 2, 9, 10, 8192),
            (APPS2, 2, 9, 10, 8192),
        ] {
            self.create(id, priority, budget, period);
            self.tasks[id].quota = pages;
            self.give(id, 1, Object::Endpoint { id: CONSOLE, badge: id as u64 }, SEND);
            self.give(id, 3, Object::Endpoint { id: STORE, badge: id as u64 }, SEND);
            self.give(id, 4, Object::Endpoint { id: NET, badge: id as u64 }, SEND);
            self.give(id, 5, Object::Endpoint { id: ENTROPY, badge: id as u64 }, SEND);
            self.give(id, 6, Object::Endpoint { id: CLOCK, badge: id as u64 }, SEND);
        }
        self.give(SUPERVISOR, 0, port(FAULTS), RECEIVE);
        self.tasks[TERMINAL].space.map(machine::DEVICE_VA, machine::UART, Access::Device);
        self.tasks[TERMINAL].caps[1] = None; // it is the console
        self.give(TERMINAL, 0, port(CONSOLE), RECEIVE);
        self.give(TERMINAL, 2, Object::Interrupt { line: 33 }, RECEIVE);
        self.give(SHELL, 0, port(REPLIES), RECEIVE);
        self.give(SHELL, 2, Object::Observe, SEND);
        self.give(SHELL, 7, Object::Power, SEND);
        self.give(SHELL, 8, Object::Endpoint { id: FAULTS, badge: SHELL as u64 }, SEND);
        for id in [TERMINAL, APPS, APPS2] {
            self.give(id, 7, Object::Endpoint { id: REPLIES, badge: id as u64 }, SEND);
        }
        self.give(SUPERVISOR, 2, Object::Observe, SEND);
        for (id, endpoint) in [(APPS, RUN), (APPS2, RUN2)] {
            self.give(id, 0, port(endpoint), RECEIVE);
            self.give(SHELL, 6 + id, Object::Endpoint { id: endpoint, badge: SHELL as u64 }, SEND);
        }
        let mut found = 0;
        for (index, (id, endpoint, pages, device)) in [
            (DISK, STORE, 2048, machine::find_device(2)),
            (NETWORK, NET, 3072, machine::find_device(1)),
            (RANDOM, ENTROPY, 16, machine::find_device(4)),
            (TIME, CLOCK, 16, machine::find_clock()),
        ]
        .into_iter()
        .enumerate()
        {
            let Some(device) = device else { continue };
            self.start_driver(id, endpoint, device);
            self.tasks[id].quota = pages;
            found |= 1 << index;
        }
        if found & 1 != 0 {
            self.give(DISK, 6, Object::Endpoint { id: CLOCK, badge: DISK as u64 }, SEND);
        }
        if found & 2 != 0 {
            self.give(NETWORK, 1, Object::Endpoint { id: CONSOLE, badge: NETWORK as u64 }, SEND);
            self.give(NETWORK, 3, Object::Endpoint { id: STORE, badge: NETWORK as u64 }, SEND);
            self.give(NETWORK, 5, Object::Endpoint { id: ENTROPY, badge: NETWORK as u64 }, SEND);
            self.give(NETWORK, 6, Object::Endpoint { id: CLOCK, badge: NETWORK as u64 }, SEND);
            self.give(NETWORK, 7, Object::Observe, SEND);
        }
        // Whoever uses files shares one buffer with the disk's task, so contents are never copied through the kernel.
        for (index, id) in [SHELL, APPS, APPS2, NETWORK].into_iter().enumerate() {
            for page in 0..SHARED_PAGES {
                let (real, step) = (machine::frame(), (index * SHARED_PAGES + page) * PAGE);
                if id != NETWORK || found & 2 != 0 {
                    self.tasks[id].space.map(SHARED_VA + page * PAGE, real, Access::ReadWrite);
                }
                if found & 1 != 0 {
                    self.tasks[DISK].space.map(SHARED_VA + step, real, Access::ReadWrite);
                }
            }
        }
        // The shell may restart everything but the supervisor, and the supervisor everything.
        for id in 1..=TIME {
            if self.tasks[id].starts > 0 {
                self.give(SUPERVISOR, 6 + id, Object::Task { id }, SEND);
            }
        }
        for id in 0..TASKS {
            if self.tasks[id].starts > 0 {
                self.tasks[id].context.x[2] = if id < DISK { found } else { self.tasks[id].context.x[2] };
                if id < DISK {
                    self.tasks[id].hints[0] = found;
                }
            }
        }
    }
}

/// Who is who in the live system, shared with its source.
pub mod roles {
    include!("../../system/src/roles.rs");
}

#[no_mangle]
extern "C" fn on_sync(esr: u64, far: u64) -> *mut Context {
    let kernel = enter();
    kernel.time();
    match esr >> 26 {
        0x15 => kernel.call(),
        reason => kernel.fault(reason, far),
    }
    kernel.schedule()
}

#[no_mangle]
extern "C" fn on_irq() -> *mut Context {
    let kernel = enter();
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
