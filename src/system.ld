/* VeedPack: where everything is in RAM. The program is loaded to address 0, so constants and variables with a start value are already at
 * their place. The area behind heap_end belongs to nobody up to 0x7FF000; there is the page that survives a restart (SURVIVOR). */
ENTRY(_start)

SECTIONS
{
    . = 0;
    .text : { KEEP(*(.vectors)) *(.text .text.*) *(.rodata .rodata.*) }
    .data : ALIGN(4) { *(.data .data.*) }
    loader_image = ALIGN(4);                                /* only in programs with a rescue mode, which copies it to its place */
    .loader 0x7E0000 : AT(loader_image) { *(.loader.start) *(.loader .loader.*) . = ALIGN(4); }
    loader_image_end = loader_image + SIZEOF(.loader);
    .bss ALIGN(loader_image_end, 32) (NOLOAD) : {
        bss_start = .;
        *(.bss .bss.* COMMON)
        . = ALIGN(32);
        bss_end = .;
    }
    heap_start = ALIGN(32);
    heap_end = 0x7E0000;
    ASSERT(heap_start < heap_end, "the program is too large")
    /DISCARD/ : { *(.ARM.*) *(.comment) *(.note*) }
}
