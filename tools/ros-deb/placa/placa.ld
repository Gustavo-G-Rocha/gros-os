/* mps2-an385: 4 MB no endereço 0 (programa) e 4 MB em 0x20000000 (dados e pilha) */
MEMORY { ROM (rx) : ORIGIN = 0, LENGTH = 4M  RAM (rwx) : ORIGIN = 0x20000000, LENGTH = 4M }
_topo = ORIGIN(RAM) + LENGTH(RAM);
SECTIONS {
  .text : { KEEP(*(.vetores)) *(.text*) *(.rodata*) . = ALIGN(4); } > ROM
  .ARM.exidx : { *(.ARM.exidx* .ARM.extab*) . = ALIGN(4); } > ROM
  _dados_rom = LOADADDR(.data);
  .data : { _dados = .; *(.data*) . = ALIGN(4); _fim_dados = .; } > RAM AT > ROM
  .bss : { _bss = .; *(.bss*) *(COMMON) . = ALIGN(4); _fim_bss = .; } > RAM
  end = .;
}
