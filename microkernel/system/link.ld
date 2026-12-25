ENTRY(_start)
PHDRS { text PT_LOAD FLAGS(5); data PT_LOAD FLAGS(6); }
SECTIONS {
  . = 0x1000000000;
  .text : { KEEP(*(.text.boot)) *(.text .text.*) *(.rodata .rodata.*) } :text
  . = 0x1000170000;
  .data : { *(.data .data.*) *(.bss .bss.*) *(COMMON) BYTE(0) } :data
  /DISCARD/ : { *(.eh_frame*) *(.comment) }
}
