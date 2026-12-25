// Tasks. Those up to APPS2 are ordinary programs; the others each hold one device.
pub const SUPERVISOR: usize = 0;
pub const TERMINAL: usize = 1;
pub const SHELL: usize = 2;
pub const APPS: usize = 3;
pub const APPS2: usize = 4;
pub const DISK: usize = 5;
pub const NETWORK: usize = 6;
pub const RANDOM: usize = 7;
pub const TIME: usize = 8;
// Where each listens.
pub const FAULTS: usize = 0;
pub const CONSOLE: usize = 1;
pub const STORE: usize = 2;
pub const NET: usize = 3;
pub const ENTROPY: usize = 4;
pub const CLOCK: usize = 5;
pub const REPLIES: usize = 6;
pub const RUN: usize = 7;
pub const RUN2: usize = 8;
// One buffer for moving files, as large as a file may be.
pub const SHARED_PAGES: usize = 1024;
