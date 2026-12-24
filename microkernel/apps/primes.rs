#![no_std]
#![no_main]
include!("wasi.rs");

const LIMIT: usize = 200_000;
static mut MARKED: [bool; LIMIT] = [false; LIMIT];

#[no_mangle]
extern "C" fn _start() {
    let (begun, mut found) = (milliseconds(), 0);
    let marked = unsafe { &mut *core::ptr::addr_of_mut!(MARKED) };
    for number in 2..LIMIT {
        if !marked[number] {
            found += 1;
            let mut other = number * number;
            while other < LIMIT {
                marked[other] = true;
                other += number;
            }
        }
    }
    say!("{found} primes below {LIMIT}, in {} ms\n", milliseconds() - begun);
}
