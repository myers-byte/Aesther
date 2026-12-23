ENTRY(_start)
PHDRS { text PT_LOAD FLAGS(5); data PT_LOAD FLAGS(6); }
SECTIONS {
  . = 0x40200000;
  .text : { KEEP(*(.text.boot)) *(.text .text.*) } :text
  .rodata : { *(.rodata .rodata.*) } :text
  __text_end = .;
  ASSERT(__text_end <= 0x40400000, "hypervisor code exceeds its 2 MiB mapping")
  . = 0x40400000;
  .data : { *(.data .data.*) } :data
  .bss (NOLOAD) : ALIGN(16) { __bss_start = .; *(.bss .bss.*) *(COMMON) . = ALIGN(16); __bss_end = .; } :data
  .stack (NOLOAD) : ALIGN(16) { . += 0x10000; __stack_top = .; } :data
  ASSERT(. <= 0x41000000, "hypervisor data exceeds its space")
  /DISCARD/ : { *(.eh_frame*) *(.comment) }
}
