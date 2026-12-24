#![no_std]
#![no_main]
include!("wasi.rs");

#[no_mangle]
extern "C" fn _start() {
    say!("Hello from WebAssembly.\n");
    say!("I run in an interpreter, in a task that holds no device, on a microkernel.\n");
    say!("Nothing I do can reach the disk's or the network's memory.\n");
}
