#![no_std]
#![no_main]
include!("wasi.rs");

#[no_mangle]
extern "C" fn _start() {
    let secret = random() % 100 + 1;
    say!("I am thinking of a number from 1 to 100.\n");
    for tries in 1.. {
        say!("Your guess: ");
        let (mut line, mut size) = ([0u8; 32], 0);
        let part = Part(line.as_mut_ptr(), line.len());
        unsafe { fd_read(0, &part, 1, &mut size) };
        match core::str::from_utf8(&line[..size]).unwrap_or("").trim().parse::<u32>() {
            Ok(guess) if guess < secret => say!("Higher.\n"),
            Ok(guess) if guess > secret => say!("Lower.\n"),
            Ok(_) => {
                say!("Yes. It took you {tries}.\n");
                return;
            }
            Err(_) => say!("That is not a number.\n"),
        }
    }
}
