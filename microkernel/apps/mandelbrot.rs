#![no_std]
#![no_main]
include!("wasi.rs");

#[no_mangle]
extern "C" fn _start() {
    for y in -12..=12 {
        let mut line = [b' '; 77];
        for (x, letter) in line.iter_mut().enumerate() {
            let (a, b) = (x as f64 / 28.0 - 2.1, y as f64 / 10.0);
            let (mut re, mut im, mut steps) = (0.0, 0.0, 0);
            while re * re + im * im < 4.0 && steps < 90 {
                (re, im, steps) = (re * re - im * im + a, 2.0 * re * im + b, steps + 1);
            }
            *letter = b" .:-=+*#%@"[steps / 10];
        }
        say!("{}\n", core::str::from_utf8(&line).unwrap_or(""));
    }
}
