fn main() {
    let here = std::env::var("CARGO_MANIFEST_DIR").unwrap();
    println!("cargo:rustc-link-arg=-T{here}/link.ld");
    println!("cargo:rerun-if-changed=link.ld");
    println!("cargo:rerun-if-env-changed=AETHER_MK_USER");
    println!("cargo:rerun-if-env-changed=AETHER_MK_SYSTEM");
}
