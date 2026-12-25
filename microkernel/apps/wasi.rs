// The few WASI calls the small programs here use. Larger programs simply use their language's own library.
#[repr(C)]
struct Part(*const u8, usize);

#[link(wasm_import_module = "wasi_snapshot_preview1")]
extern "C" {
    fn fd_write(fd: i32, parts: *const Part, count: usize, wrote: *mut usize) -> i32;
    #[allow(dead_code)]
    fn fd_read(fd: i32, parts: *const Part, count: usize, read: *mut usize) -> i32;
    #[allow(dead_code)]
    fn clock_time_get(which: i32, precision: i64, at: *mut u64) -> i32;
    #[allow(dead_code)]
    fn random_get(at: *mut u8, size: usize) -> i32;
}
#[link(wasm_import_module = "aether")]
extern "C" {
    #[allow(dead_code)]
    fn sleep_ms(ticks: u32);
}

struct Out;
impl core::fmt::Write for Out {
    fn write_str(&mut self, text: &str) -> core::fmt::Result {
        let (part, mut wrote) = (Part(text.as_ptr(), text.len()), 0);
        unsafe { fd_write(1, &part, 1, &mut wrote) };
        Ok(())
    }
}
macro_rules! say {
    ($($part:tt)*) => {{ use core::fmt::Write; let _ = write!(Out, $($part)*); }};
}
#[allow(dead_code)]
fn random() -> u32 {
    let mut bytes = [0; 4];
    unsafe { random_get(bytes.as_mut_ptr(), 4) };
    u32::from_le_bytes(bytes)
}
#[allow(dead_code)]
fn milliseconds() -> u64 {
    let mut now = 0;
    unsafe { clock_time_get(1, 1, &mut now) };
    now / 1_000_000
}
#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    core::arch::wasm32::unreachable()
}
