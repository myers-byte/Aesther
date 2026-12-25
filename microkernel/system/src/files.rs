//! Files that survive a power cut. New contents go to free space; then a new index, with a checksum and a
//! higher number, replaces the older of two. At every moment one complete index is on the disk.

use crate::drivers::{crash, load, store, Virtio, QUEUE, DMA};
use crate::*;
use alloc::vec;
use alloc::vec::Vec;

const SECTOR: usize = 512;
const PAGE: usize = 4096;
const FILES: usize = 126;
const INDEX_SECTORS: u64 = 17; // a heading and 126 entries of 64 bytes, rounded up
const FIRST: u64 = 2 * INDEX_SECTORS + 6;
const MARK: &[u8; 8] = b"AETHERF1";
pub const NAME: usize = 40;

pub const LIST: u64 = 1;
pub const READ: u64 = 2;
pub const WRITE: u64 = 3;
pub const REMOVE: u64 = 4;
pub const ROOM: u64 = 5;
pub const NONE: u64 = 9; // there is no such file
pub const FULL: u64 = 8;
pub const DAMAGED: u64 = 7;

#[derive(Clone, Copy)]
struct Entry {
    name: [u8; NAME],
    size: u32,
    start: u32,
    sum: u32,
    at: u32,
}

pub fn checksum(bytes: &[u8]) -> u32 {
    let mut sum = !0u32;
    for byte in bytes {
        sum ^= *byte as u32;
        for _ in 0..8 {
            sum = if sum & 1 != 0 { sum >> 1 ^ 0xEDB8_8320 } else { sum >> 1 };
        }
    }
    !sum
}

struct Disk {
    device: Virtio,
    sectors: u64,
}

impl Disk {
    fn transfer(&mut self, kind: u32, sector: u64, size: usize) -> bool {
        const REQUEST: usize = 2 * PAGE;
        store(DMA + REQUEST, kind);
        store(DMA + REQUEST + 4, 0u32);
        store(DMA + REQUEST + 8, sector);
        store(DMA + REQUEST + 16, 0xFFu8);
        let (head, tail) = ((REQUEST, 16, false), (REQUEST + 16, 1, true));
        if kind == 4 {
            self.device.offer(0, 0, &[head, tail]);
        } else {
            self.device.offer(0, 0, &[head, (3 * PAGE, size as u32, kind == 0), tail]);
        }
        self.device.finish(0, 10_000).is_some() && load::<u8>(DMA + REQUEST + 16) == 0
    }

    fn read(&mut self, sector: u64, into: &mut [u8]) -> bool {
        let mut at = sector;
        for part in into.chunks_mut(PAGE) {
            let size = part.len().div_ceil(SECTOR) * SECTOR;
            if at + (size / SECTOR) as u64 > self.sectors || !self.transfer(0, at, size) {
                return false;
            }
            unsafe { core::ptr::copy_nonoverlapping((DMA + 3 * PAGE) as *const u8, part.as_mut_ptr(), part.len()) };
            at += (size / SECTOR) as u64;
        }
        true
    }

    fn write(&mut self, sector: u64, from: &[u8]) -> bool {
        let mut at = sector;
        for part in from.chunks(PAGE) {
            let size = part.len().div_ceil(SECTOR) * SECTOR;
            let buffer = (DMA + 3 * PAGE) as *mut u8;
            unsafe {
                core::ptr::write_bytes(buffer, 0, size);
                core::ptr::copy_nonoverlapping(part.as_ptr(), buffer, part.len());
            }
            if at + (size / SECTOR) as u64 > self.sectors || !self.transfer(1, at, size) {
                return false;
            }
            at += (size / SECTOR) as u64;
        }
        true
    }

    fn flush(&mut self) -> bool {
        self.transfer(4, 0, 0)
    }
}

struct Store {
    disk: Disk,
    files: Vec<Entry>,
    number: u64,
}

impl Store {
    fn open(mut disk: Disk) -> Store {
        let mut best: Option<(u64, Vec<Entry>)> = None;
        for slot in 0..2 {
            let mut raw = vec![0u8; INDEX_SECTORS as usize * SECTOR];
            if !disk.read(slot * INDEX_SECTORS, &mut raw) {
                continue;
            }
            let word = |at: usize| u32::from_le_bytes(raw[at..at + 4].try_into().unwrap());
            let number = u64::from_le_bytes(raw[8..16].try_into().unwrap());
            let count = word(16) as usize;
            if &raw[..8] != MARK || count > FILES || word(20) != checksum(&raw[24..64 + count * 64]) {
                continue;
            }
            let files = (0..count)
                .map(|index| {
                    let at = 64 + index * 64;
                    let name = raw[at..at + NAME].try_into().unwrap();
                    Entry { name, size: word(at + 40), start: word(at + 44), sum: word(at + 48), at: word(at + 52) }
                })
                .collect();
            if best.as_ref().is_none_or(|(known, _)| number > *known) {
                best = Some((number, files));
            }
        }
        let (number, files) = best.unwrap_or_default();
        Store { disk, files, number }
    }

    fn save(&mut self, files: Vec<Entry>) -> bool {
        let mut raw = vec![0u8; 64 + files.len() * 64];
        raw[..8].copy_from_slice(MARK);
        raw[8..16].copy_from_slice(&(self.number + 1).to_le_bytes());
        raw[16..20].copy_from_slice(&(files.len() as u32).to_le_bytes());
        for (index, file) in files.iter().enumerate() {
            let at = 64 + index * 64;
            raw[at..at + NAME].copy_from_slice(&file.name);
            for (place, value) in [(40, file.size), (44, file.start), (48, file.sum), (52, file.at)] {
                raw[at + place..at + place + 4].copy_from_slice(&value.to_le_bytes());
            }
        }
        let sum = checksum(&raw[24..]);
        raw[20..24].copy_from_slice(&sum.to_le_bytes());
        let slot = (self.number + 1) % 2 * INDEX_SECTORS;
        let done = self.disk.flush() && self.disk.write(slot, &raw) && self.disk.flush();
        if done {
            (self.number, self.files) = (self.number + 1, files);
        }
        done
    }

    fn find(&self, name: &[u8; NAME]) -> Option<usize> {
        self.files.iter().position(|file| file.name == *name)
    }

    fn sectors(size: u32) -> u64 {
        (size as u64).div_ceil(SECTOR as u64)
    }

    /// The first gap that is large enough and holds nothing the current index points to.
    fn gap(&self, wanted: u64) -> Option<u64> {
        let mut used: Vec<(u64, u64)> =
            self.files.iter().map(|file| (file.start as u64, Self::sectors(file.size))).collect();
        used.sort_unstable();
        let mut at = FIRST;
        for (start, size) in used {
            if start >= at + wanted {
                break;
            }
            at = at.max(start + size);
        }
        (at + wanted <= self.disk.sectors).then_some(at)
    }

    fn write(&mut self, name: [u8; NAME], data: &[u8]) -> u64 {
        let known = self.find(&name);
        if known.is_none() && self.files.len() == FILES {
            return FULL;
        }
        let Some(start) = self.gap(Self::sectors(data.len() as u32)) else {
            return FULL;
        };
        if !self.disk.write(start, data) {
            return 2;
        }
        let entry =
            Entry { name, size: data.len() as u32, start: start as u32, sum: checksum(data), at: date() as u32 };
        let mut files = self.files.clone();
        match known {
            Some(index) => files[index] = entry,
            None => files.push(entry),
        }
        if self.save(files) { 0 } else { 2 }
    }
}

/// The buffer a caller shares with this task.
fn buffer(badge: u64) -> Option<&'static mut [u8]> {
    let index = [SHELL, APPS, APPS2, NETWORK].iter().position(|id| *id as u64 == badge)?;
    Some(unsafe { core::slice::from_raw_parts_mut((SHARED + index * SHARED_SIZE) as *mut u8, SHARED_SIZE) })
}

pub fn run(memory: u64, offset: u64) -> ! {
    let Some(device) = Virtio::start(memory, offset, 1 << 9, 1, QUEUE) else { crash() };
    let sectors: u64 = load(device.registers + 0x100);
    let mut store = Store::open(Disk { device, sectors });
    loop {
        let message = receive(0);
        if message.words[0] == 99 {
            crash(); // only `crash disk` asks for this
        }
        let Some(shared) = buffer(message.badge) else {
            reply([1, 0, 0, 0], 0);
            continue;
        };
        let name: [u8; NAME] = shared[..NAME].try_into().unwrap();
        let size = message.words[1] as usize;
        let answer = match message.words[0] {
            LIST => {
                let mut at = 0;
                for file in &store.files {
                    shared[at..at + NAME].copy_from_slice(&file.name);
                    shared[at + NAME..at + NAME + 4].copy_from_slice(&file.size.to_le_bytes());
                    shared[at + NAME + 4..at + NAME + 8].copy_from_slice(&file.at.to_le_bytes());
                    at += NAME + 8;
                }
                [0, store.files.len() as u64, 0, 0]
            }
            READ => match store.find(&name).map(|index| store.files[index]) {
                None => [NONE, 0, 0, 0],
                Some(file) => {
                    let into = &mut shared[..file.size as usize];
                    let good = store.disk.read(file.start as u64, into) && checksum(into) == file.sum;
                    [if good { 0 } else { DAMAGED }, file.size as u64, 0, 0]
                }
            },
            WRITE if name[0] != 0 && size <= SHARED_SIZE - 64 => [store.write(name, &shared[64..64 + size]), 0, 0, 0],
            REMOVE => match store.find(&name) {
                None => [NONE, 0, 0, 0],
                Some(index) => {
                    let mut files = store.files.clone();
                    files.remove(index);
                    [if store.save(files) { 0 } else { 2 }, 0, 0, 0]
                }
            },
            ROOM => {
                let used: u64 = store.files.iter().map(|file| Store::sectors(file.size)).sum();
                [0, used * 512, (store.disk.sectors - FIRST) * 512, store.number]
            }
            _ => [1, 0, 0, 0],
        };
        reply(answer, 0);
    }
}

// --- for programs that use files ---

fn put_name(name: &str) -> bool {
    let bytes = name.as_bytes();
    let good = !bytes.is_empty()
        && bytes.len() < NAME
        && bytes.iter().all(|byte| byte.is_ascii_alphanumeric() || b"._-".contains(byte));
    if good {
        shared()[..NAME].fill(0);
        shared()[..bytes.len()].copy_from_slice(bytes);
    }
    good
}

fn told(status: u64, answer: u64) -> Result<u64, &'static str> {
    match (status, answer) {
        (0, 0) => Ok(0),
        (0, NONE) => Err("there is no such file"),
        (0, FULL) => Err("the disk is full"),
        (0, DAMAGED) => Err("this file is damaged"),
        (0, _) => Err("the disk did not answer"),
        _ => Err("this machine has no disk"),
    }
}

pub fn read(name: &str) -> Result<&'static [u8], &'static str> {
    if !put_name(name) {
        return Err("a file name is letters, digits, dots, dashes and underscores");
    }
    let found = call(3, [READ, 0, 0, 0]);
    told(found.status, found.words[0]).map(|_| &shared()[..found.words[1] as usize])
}

pub fn write(name: &str, data: &[u8]) -> Result<u64, &'static str> {
    if data.len() > SHARED_SIZE - 64 {
        return Err("a file is at most 4 MiB");
    }
    shared()[64..64 + data.len()].copy_from_slice(data);
    if !put_name(name) {
        return Err("a file name is letters, digits, dots, dashes and underscores");
    }
    let found = call(3, [WRITE, data.len() as u64, 0, 0]);
    told(found.status, found.words[0])
}

pub fn remove(name: &str) -> Result<u64, &'static str> {
    if !put_name(name) {
        return Err("there is no such file");
    }
    let found = call(3, [REMOVE, 0, 0, 0]);
    told(found.status, found.words[0])
}

pub fn list() -> Result<Vec<(String, u32, u32)>, &'static str> {
    let found = call(3, [LIST, 0, 0, 0]);
    told(found.status, found.words[0])?;
    let number = |at: usize| u32::from_le_bytes(shared()[at..at + 4].try_into().unwrap());
    let mut files: Vec<_> = (0..found.words[1] as usize)
        .map(|index| {
            let at = index * (NAME + 8);
            let raw = &shared()[at..at + NAME];
            let end = raw.iter().position(|byte| *byte == 0).unwrap_or(NAME);
            (text(&raw[..end]), number(at + NAME), number(at + NAME + 4))
        })
        .collect();
    files.sort();
    Ok(files)
}

/// Bytes used, bytes in all, and how many times the index has been replaced.
pub fn room() -> Result<(u64, u64, u64), &'static str> {
    let found = call(3, [ROOM, 0, 0, 0]);
    told(found.status, found.words[0])?;
    Ok((found.words[1], found.words[2], found.words[3]))
}
