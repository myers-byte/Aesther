#![no_std]
#![no_main]
include!("wasi.rs");

const W: usize = 64;
const H: usize = 20;

#[no_mangle]
extern "C" fn _start() {
    let mut cells = [[false; W]; H];
    for row in &mut cells {
        for cell in row {
            *cell = random() % 4 == 0;
        }
    }
    say!("\x1b[2J");
    for step in 1..=120 {
        let mut picture = [b' '; (W + 1) * H];
        for y in 0..H {
            for x in 0..W {
                picture[y * (W + 1) + x] = if cells[y][x] { b'#' } else { b' ' };
            }
            picture[y * (W + 1) + W] = b'\n';
        }
        say!("\x1b[H{}generation {step}, Ctrl-C stops it ", core::str::from_utf8(&picture).unwrap_or(""));
        let old = cells;
        for y in 0..H {
            for x in 0..W {
                let mut near = 0;
                for dy in [H - 1, 0, 1] {
                    for dx in [W - 1, 0, 1] {
                        near += usize::from((dy, dx) != (0, 0) && old[(y + dy) % H][(x + dx) % W]);
                    }
                }
                cells[y][x] = near == 3 || near == 2 && old[y][x];
            }
        }
        unsafe { sleep_ms(100) };
    }
}
