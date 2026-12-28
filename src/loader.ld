/* VeedPack: the loader of src/drivers/rescue.c as a program of its own. It may only need what is in its own sections: when it runs, there is
 * another program at address 0. Whatever is missing here is an error. */
ENTRY(loader_start)

SECTIONS
{
    . = 0x7E0000;
    .loader : { *(.loader.start) *(.loader .loader.*) }
    ASSERT(SIZEOF(.loader) <= 0x1000, "the loader is too large")
    /DISCARD/ : { *(.text .text.* .rodata .rodata.* .data .data.* .bss .bss.* COMMON) *(.ARM.*) *(.comment) *(.note*) }
}
